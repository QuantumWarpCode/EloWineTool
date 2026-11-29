"""Command construction and process launching for all supported runner types."""

from __future__ import annotations

import os
import shlex
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .game_fields import CONTROLLER_BACKENDS, wrapper_override
from .games import is_game_installed
from .models import EMULATOR_TYPES, PREFIX_TYPES, PROTON_TYPES, STEAM_TOOL_TYPES, WINE_TYPES, Runner
from .paths import Paths
from .prefix_fields import prefix_config_env
from .settings import Settings
from .utils import (
    EWTError,
    apk_package_id,
    describe_command,
    expand,
    find_steam_roots,
    run_command,
    slugify,
)


def steam_data_path() -> str:
    """Return the resolved Steam data directory used by compatibility tools."""
    roots = find_steam_roots()
    return str(roots[0].resolve()) if roots else str(Path.home() / ".local/share/Steam")


def steam_client_path() -> str:
    return steam_data_path()


def runner_env(
    runner: Runner,
    prefix: dict[str, Any] | None,
    game: dict[str, Any] | None,
    settings: Settings,
) -> dict[str, str]:
    env: dict[str, str] = {}
    prefs = settings.get("preferences", {})

    if runner.type in WINE_TYPES:
        if prefix:
            env["WINEPREFIX"] = str(prefix["path"])
            env["WINEARCH"] = str(prefix.get("arch", "win64"))
    elif runner.type in PROTON_TYPES:
        if prefix:
            env["STEAM_COMPAT_DATA_PATH"] = str(prefix["path"])
            proton_pfx = Path(prefix["path"]) / "pfx"
            if proton_pfx.is_dir():
                env["WINEPREFIX"] = str(proton_pfx)
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = steam_client_path()
        if game:
            executable = game.get("exe") or game.get("rom") or game.get("apk")
            if executable:
                env["STEAM_COMPAT_INSTALL_PATH"] = str(Path(executable).parent)
            env["STEAM_COMPAT_APP_ID"] = str(game.get("steam_appid") or "0")
    elif runner.type == "lepton":
        if os.uname().machine != "aarch64":
            raise EWTError(
                f"Lepton is an aarch64-only compatibility tool; this host is {os.uname().machine}. "
                "EloWineTool will not start it with emulation."
            )
        if prefix:
            env["STEAM_COMPAT_DATA_PATH"] = str(prefix["path"])
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = steam_client_path()
        apk = (game or {}).get("apk")
        if apk:
            env["STEAM_COMPAT_INSTALL_PATH"] = str(Path(apk).parent)
            env["APP_PATH"] = str(apk)
        env["LEPTON_CONTEXT"] = str((game or {}).get("lepton_context") or slugify((game or {}).get("name", "lepton-game")))
        env.pop("SteamAppId", None)
        # Lepton re-execs itself through `setpgid` unless IS_PARENT is set. GUI
        # launches are already started in their own session, so that re-exec
        # fails with EPERM and the game never starts. We provide the process
        # group ourselves and skip Lepton's redundant re-exec.
        env["IS_PARENT"] = "true"
        # Lepton's metadata extractor is an aarch64 ELF. On x86_64 hosts qemu
        # needs to know where the aarch64 dynamic loader lives.
        if os.uname().machine != "aarch64":
            env.setdefault("QEMU_LD_PREFIX", "/usr/aarch64-linux-gnu")
        # Ordinary APK games need Lepton's 2D screen; VR-only titles can opt
        # out in their game-level env with APP_WANTS_FLATSCREEN=false.
        env.setdefault("APP_WANTS_FLATSCREEN", "true")
    elif runner.type in STEAM_TOOL_TYPES:
        appid = str((game or {}).get("steam_appid") or "0")
        steam_root = Path(steam_data_path())
        env["SteamAppId"] = appid
        env["SteamGameId"] = appid
        env["STEAM_COMPAT_APP_ID"] = appid
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(steam_root)
        if appid != "0":
            env["STEAM_COMPAT_DATA_PATH"] = str(steam_root / "steamapps/compatdata" / appid)
        executable = (game or {}).get("exe") or (game or {}).get("rom")
        if executable:
            env["STEAM_COMPAT_INSTALL_PATH"] = str(Path(executable).parent)

    wine_debug = prefs.get("wine_debug", "-all")
    if wine_debug and runner.type not in {
        "retroarch", "browser", "native", "steam", "waydroid",
        *STEAM_TOOL_TYPES,
        *EMULATOR_TYPES,
    }:
        env["WINEDEBUG"] = str(wine_debug)
    hud = prefs.get("dxvk_hud", "")
    if hud:
        env["DXVK_HUD"] = str(hud)
    if prefs.get("vkbasalt"):
        env["ENABLE_VKBASALT"] = "1"
    if prefs.get("mangohud_env"):
        env["MANGOHUD"] = "1"
    for key, value in (prefs.get("env", {}) or {}).items():
        env[str(key)] = str(value)
    if prefix and runner.type in PREFIX_TYPES:
        env.update(prefix_config_env(prefix))
    for key, value in ((game or {}).get("env", {}) or {}).items():
        env[str(key)] = str(value)
    return env


def _gamescope_args(raw: str) -> list[str]:
    """Normalize a gamescope option string, including Steam-style launch options.

    Accepts plain flags, an optional leading ``gamescope`` binary, and an
    optional ``%command%`` placeholder. The wrapper builder supplies the binary
    and appends the real game command, so both are stripped here.
    """
    try:
        parts = shlex.split(raw)
    except ValueError:
        parts = raw.split()
    if parts and Path(parts[0]).name == "gamescope":
        parts = parts[1:]
    if "%command%" in parts:
        # Anything after the placeholder is a game argument, not a gamescope
        # flag; the real command is appended by the wrapper builder.
        parts = parts[:parts.index("%command%")]
    return parts


def _steam_launch_options_tail(current: str) -> str:
    """Return game arguments after an existing ``%command%`` placeholder."""
    try:
        parts = shlex.split(current)
    except ValueError:
        parts = current.split()
    if "%command%" not in parts:
        return current.strip()
    return shlex.join(parts[parts.index("%command%") + 1:])


def expected_steam_launch_options(
    game: dict[str, Any], settings: Settings, current: str = ""
) -> str:
    """Expected Steam Launch Options for a game's EloWineTool wrapper settings.

    Only the gamescope prefix is managed; unrelated trailing game arguments are
    preserved so syncing does not discard user data.
    """
    prefs = settings.get("preferences", {})
    override = wrapper_override(game, "gamescope")
    enabled = bool(prefs.get("gamescope", False)) if override is None else override
    tail = _steam_launch_options_tail(current)

    if not enabled:
        try:
            current_parts = shlex.split(current)
        except ValueError:
            current_parts = current.split()
        if "gamescope" in current_parts:
            return tail
        return current.strip()

    raw = game.get("gamescope_args")
    if raw is None:
        raw = prefs.get("gamescope_args", "")
    flags = _gamescope_args(str(raw))
    prefix = " ".join(["gamescope", *flags, "%command%"])
    return f"{prefix} {tail}".strip()


def describe_controller_handoff(
    game: dict[str, Any],
    settings: Settings,
    current_steam_options: str = "",
) -> dict[str, Any]:
    """Summarize advisory controller metadata and the existing handoff controls.

    This is read-only. Steam Input profiles are configured in Steam and
    Gamescope is already controlled by ``wrappers.gamescope`` and
    ``gamescope_args``; this helper only describes those settings.
    """
    controller = game.get("controller")
    controller = controller if isinstance(controller, dict) else {}
    backend = str(controller.get("backend") or "manual")
    if backend not in CONTROLLER_BACKENDS:
        backend = "manual"
    prefs = settings.get("preferences", {})
    override = wrapper_override(game, "gamescope")
    gamescope_enabled = bool(prefs.get("gamescope", False)) if override is None else override
    return {
        "profile": str(controller.get("profile") or ""),
        "backend": backend,
        "notes": str(controller.get("notes") or ""),
        "gamescope_enabled": gamescope_enabled,
        "steam_launch_options": expected_steam_launch_options(
            game, settings, current_steam_options,
        ),
        "read_only": True,
    }


def _wrappers(
    game: dict[str, Any], runner: Runner, settings: Settings, tools: dict[str, str]
) -> list[list[str]]:
    prefs = settings.get("preferences", {})
    wrappers: list[list[str]] = []

    def enabled(name: str) -> bool:
        override = wrapper_override(game, name)
        return bool(prefs.get(name, False)) if override is None else override

    if enabled("gamemode") and tools.get("gamemoderun"):
        wrappers.append([tools["gamemoderun"]])
    if enabled("gamescope") and tools.get("gamescope"):
        # Steam, Waydroid and launcher handoffs own their own window/session;
        # their short-lived commands exit before gamescope can show anything.
        handoff = (
            runner.type in {"steam", "waydroid"}
            or bool(game.get("launch_command"))
            or bool(game.get("launch_via_steam"))
        )
        if not handoff or wrapper_override(game, "gamescope") is True:
            raw = game.get("gamescope_args")
            if raw is None:
                raw = prefs.get("gamescope_args", "")
            wrappers.append([tools["gamescope"], *_gamescope_args(str(raw))])
    if enabled("mangohud") and tools.get("mangohud"):
        wrappers.append([tools["mangohud"]])
    return wrappers


def protontricks_launch_argv(
    game: dict[str, Any],
    exe: str | None,
    args: str | None,
    tools: dict[str, str],
) -> list[str]:
    """Build a ``protontricks-launch`` command for a Steam Proton game."""
    appid = str(game.get("steam_appid") or "").strip()
    if not appid or appid == "0":
        raise EWTError(
            f"Game {game.get('name')} needs a Steam app ID for Protontricks"
        )
    tool = tools.get("protontricks-launch")
    if not tool:
        raise EWTError(
            "protontricks-launch was not found; install Protontricks before using this option"
        )
    target_raw = exe or game.get("exe") or game.get("rom")
    if not target_raw:
        raise EWTError(f"Game {game.get('name')} has no executable configured")
    target = expand(target_raw)
    if not target.exists():
        raise EWTError(f"Executable not found: {target}")
    try:
        extra = shlex.split(str(args if args is not None else game.get("args") or ""))
    except ValueError as exc:
        raise EWTError(f"Invalid game arguments: {exc}") from exc
    return [tool, "--appid", appid, str(target), *extra]


def build_game_command(
    game: dict[str, Any],
    runner: Runner,
    prefix: dict[str, Any] | None,
    settings: Settings,
    tools: dict[str, str],
) -> tuple[list[str], dict[str, str], str | None]:
    """Return (argv, environment, working_directory)."""
    if game.get("metadata_only"):
        raise EWTError(
            "This is a metadata-only installer record; EloWineTool cannot launch it"
        )
    if not is_game_installed(game):
        raise EWTError(
            f"{game.get('name', 'This game')} is not installed; install it in Steam first"
        )
    if not runner.installed:
        raise EWTError(f"Runner {runner.name} {runner.version} is not installed")
    if not runner.enabled:
        raise EWTError(f"Runner {runner.name} is disabled")

    env = runner_env(runner, prefix, game, settings)
    args = shlex.split(str(game.get("args", "")))
    workdir = str(expand(game["workdir"])) if game.get("workdir") else None

    # Protontricks resolves the prefix from the Steam app ID and sets up Proton
    # itself. A handoff or an EloWineTool-managed prefix would conflict with it.
    if game.get("use_protontricks"):
        if runner.type not in PROTON_TYPES:
            raise EWTError("Protontricks requires a Proton runner")
        if game.get("launch_via_steam") or game.get("launch_command"):
            raise EWTError(
                "Protontricks cannot be combined with Steam or launcher handoff"
            )
        argv = protontricks_launch_argv(game, game.get("exe"), game.get("args"), tools)
        proton_env = {
            key: value for key, value in env.items()
            if key not in {"WINEPREFIX", "STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_INSTALL_PATH"}
        }
        proton_env["SteamAppId"] = str(game.get("steam_appid") or "0")
        return argv, proton_env, workdir

    # Some imported games must be handed back to their original launcher so it
    # can apply its own Wine/Proton prefix and environment. This is not a new
    # runner type; the configured runner is still validated above.
    override = game.get("launch_command")
    if override:
        argv = [str(part) for part in override]
        for wrapper in reversed(_wrappers(game, runner, settings, tools)):
            argv = [*wrapper, *argv]
        return argv, env, workdir

    # Steam-owned games keep launching through the Steam client even when
    # their runner/prefix fields describe the underlying Proton or native game.
    if game.get("launch_via_steam"):
        appid = str(game.get("steam_appid") or "")
        if not appid or appid == "0":
            raise EWTError(f"Game {game.get('name')} has no Steam app ID")
        steam_bin = tools.get("steam") or (
            str(runner.binary) if runner.type == "steam" else None
        )
        if not steam_bin:
            raise EWTError(f"Steam client not found; cannot launch {game.get('name')} through Steam")
        argv = [steam_bin, "-applaunch", appid, *args] if args else [
            steam_bin, f"steam://rungameid/{appid}"
        ]
        return argv, env, workdir

    if runner.type in PREFIX_TYPES:
        exe_raw = game.get("exe")
        if not exe_raw:
            raise EWTError(f"Game {game.get('name')} has no executable configured")
        exe = expand(exe_raw)
        if not exe.exists():
            raise EWTError(f"Executable not found: {exe}")
        if not workdir:
            workdir = str(exe.parent)
        if runner.type in WINE_TYPES:
            argv = [str(runner.binary), str(exe), *args]
        else:
            if settings.get("preferences.umu"):
                if not tools.get("umu-run"):
                    raise EWTError("umu-run not found but UMU mode is enabled")
                env["PROTONPATH"] = str(runner.directory or runner.binary.parent)
                env["GAMEID"] = str(game.get("umu_gameid") or "0")
                # runner_env() already set WINEPREFIX to <prefix>/pfx for Proton
                # when that Wine prefix exists; do not flatten it here.
                argv = [tools["umu-run"], str(exe), *args]
            else:
                argv = [str(runner.binary), "run", str(exe), *args]
    elif runner.type == "lepton":
        apk_raw = game.get("apk")
        if not apk_raw:
            raise EWTError(f"Game {game.get('name')} has no APK configured")
        apk = expand(apk_raw)
        if not apk.exists():
            raise EWTError(f"APK not found: {apk}")
        context = env.get("LEPTON_CONTEXT") or slugify(game.get("name", "game"))
        argv = [str(runner.binary), "start", context]
        if not workdir:
            workdir = str(apk.parent)
    elif runner.type == "waydroid":
        apk_raw = game.get("apk")
        package = game.get("waydroid_package")
        if not package and apk_raw:
            package = apk_package_id(expand(apk_raw))
        if not package:
            raise EWTError(f"Game {game.get('name')} has no Waydroid package ID")
        argv = [str(runner.binary), "app", "launch", str(package), *args]
        if not workdir and apk_raw:
            apk = expand(apk_raw)
            if apk.parent.is_dir():
                workdir = str(apk.parent)
    elif runner.type == "retroarch":
        rom_raw = game.get("rom")
        if not rom_raw:
            raise EWTError(f"Game {game.get('name')} has no ROM configured")
        rom = expand(rom_raw)
        if not rom.exists():
            raise EWTError(f"ROM not found: {rom}")
        core_id = game.get("core_id")
        if not core_id:
            raise EWTError(
                f"No RetroArch core selected for {game.get('name')}; edit the game and set core_id"
            )
        core = next((c for c in runner.cores if c["id"] == core_id), None)
        if not core:
            raise EWTError(f"RetroArch core {core_id!r} is not installed")
        argv = [tools.get("retroarch", str(runner.binary)), "-L", core["path"], str(rom), *args]
    elif runner.type == "browser":
        target_raw = game.get("rom") or game.get("exe")
        if not target_raw:
            raise EWTError(f"Game {game.get('name')} has no HTML file configured")
        target = expand(target_raw)
        if not target.exists():
            raise EWTError(f"HTML file not found: {target}")
        url = target.resolve().as_uri()
        if "firefox" in runner.binary.name.lower():
            argv = [str(runner.binary), "--new-window", url, *args]
        else:
            argv = [str(runner.binary), f"--app={url}", *args]
        if not workdir:
            workdir = str(target.parent)
    elif runner.type in EMULATOR_TYPES:
        target_raw = game.get("rom") or game.get("exe")
        if not target_raw:
            raise EWTError(f"Game {game.get('name')} has no ROM/game path configured")
        target = expand(target_raw)
        if not target.exists():
            raise EWTError(f"ROM/game path not found: {target}")
        if runner.type == "dolphin":
            argv = [str(runner.binary), "-e", str(target), *args]
        else:
            argv = [str(runner.binary), str(target), *args]
        if not workdir:
            workdir = str(target.parent if target.is_file() else target)
    elif runner.type in STEAM_TOOL_TYPES:
        appid = str(game.get("steam_appid") or "")
        if not appid or appid == "0":
            raise EWTError(f"Game {game.get('name')} has no Steam app ID")
        exe_raw = game.get("exe")
        if runner.type == "luxtorpeda":
            if not exe_raw:
                raise EWTError("Luxtorpeda needs a Windows executable to launch")
            target = expand(exe_raw)
            if not target.exists():
                raise EWTError(f"Executable not found: {target}")
            if not workdir:
                workdir = str(target.parent)
            argv = [str(runner.binary), "run", str(target), *args]
        elif exe_raw:
            target = expand(exe_raw)
            if not target.exists():
                raise EWTError(f"Executable not found: {target}")
            if not workdir:
                workdir = str(target.parent)
            argv = [str(runner.binary), "play", appid, str(target), *args]
        else:
            argv = [str(runner.binary), "play", appid]
    elif runner.type == "steam":
        appid = str(game.get("steam_appid") or "")
        if not appid:
            raise EWTError(f"Game {game.get('name')} has no Steam app ID")
        # The URI form cannot carry per-game arguments. When arguments are set,
        # use Steam's -applaunch form, which forwards everything after the app
        # ID to the game.
        argv = [str(runner.binary), "-applaunch", appid, *args] if args else [
            str(runner.binary), f"steam://rungameid/{appid}"
        ]
    elif runner.type == "native":
        exe_raw = game.get("exe")
        if not exe_raw:
            raise EWTError(f"Game {game.get('name')} has no executable configured")
        exe = expand(exe_raw)
        if not exe.exists():
            raise EWTError(f"Executable not found: {exe}")
        if not workdir:
            workdir = str(exe.parent)
        argv = [str(exe), *args]
    else:
        raise EWTError(f"Runner type {runner.type!r} cannot launch games")

    for wrapper in reversed(_wrappers(game, runner, settings, tools)):
        argv = [*wrapper, *argv]
    return argv, env, workdir


def ensure_waydroid_session(runner: Runner, log_callback: Any = None) -> None:
    """Start Waydroid's user session if it is not already running."""
    if runner.type != "waydroid":
        return

    def session_status() -> str:
        try:
            return run_command([str(runner.binary), "status"], timeout=10).stdout or ""
        except EWTError:
            return ""

    def session_ready() -> bool:
        if "RUNNING" not in session_status():
            return False
        # A session can report RUNNING before Waydroid's platform service is
        # available. `app list` is a cheap readiness probe for that service.
        try:
            return run_command([str(runner.binary), "app", "list"], timeout=10).returncode == 0
        except EWTError:
            return False

    if session_ready():
        return
    if log_callback:
        log_callback("Starting Waydroid session")
    subprocess.Popen(
        [str(runner.binary), "session", "start"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        time.sleep(1)
        if session_ready():
            # Give Android's activity manager a moment to settle after a cold
            # start; launching immediately can be dropped without an error.
            time.sleep(10)
            return
    raise EWTError("Waydroid session did not start within 45 seconds")


def launch(
    game: dict[str, Any],
    runner: Runner,
    prefix: dict[str, Any] | None,
    settings: Settings,
    paths: Paths,
    tools: dict[str, str],
    wait: bool = True,
    dry_run: bool = False,
    log_callback: Any = None,
) -> subprocess.CompletedProcess[str] | subprocess.Popen[bytes] | None:
    argv, env, cwd = build_game_command(game, runner, prefix, settings, tools)
    display = describe_command(argv, env)
    if log_callback:
        log_callback(display)
    else:
        print(display)
    if dry_run:
        return None

    ensure_waydroid_session(runner, log_callback)
    paths.ensure()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = paths.logs_dir / f"{slugify(game.get('name', 'game'))}-{stamp}.log"
    handle = log_path.open("wb")
    try:
        if wait:
            full_env = os.environ.copy()
            full_env.update(env)
            proc = subprocess.run(argv, env=full_env, cwd=cwd, stdout=handle, stderr=subprocess.STDOUT, check=False)
            if log_callback:
                log_callback(f"Game exited with status {proc.returncode}. Log: {log_path}")
            return proc
        full_env = os.environ.copy()
        full_env.update(env)
        proc = subprocess.Popen(argv, env=full_env, cwd=cwd, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
        pid_file = paths.cache_dir / f"{game.get('id', 'game')}.pid"
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(proc.pid), encoding="utf-8")
        if log_callback:
            log_callback(f"Launched {game.get('name')} (PID {proc.pid}). Log: {log_path}")
        return proc
    finally:
        # The child keeps the write end of the descriptor, so closing here is safe.
        handle.close()


def run_prefix_tool(
    runner: Runner,
    prefix: dict[str, Any],
    tool: str,
    args: list[str] | None,
    settings: Settings,
    tools: dict[str, str],
    timeout: float = 180,
) -> subprocess.CompletedProcess[str]:
    """Run wineboot/regedit/winetricks/cmd inside a Wine or Proton prefix."""
    from .utils import run_command  # local import keeps this module light

    if not runner.installed:
        raise EWTError(f"Runner {runner.name} {runner.version} is not installed")
    if not runner.enabled:
        raise EWTError(f"Runner {runner.name} is disabled")
    args = args or []
    env = runner_env(runner, prefix, None, settings)
    if runner.type in WINE_TYPES:
        if tool in {"cmd", "regedit"}:
            # Let Wine resolve its built-in Windows binaries from the prefix.
            argv = [str(runner.binary), tool, *args]
        elif Path(tool).is_absolute():
            argv = [str(runner.binary), tool, *args]
        else:
            binary = tools.get(tool) or str((runner.directory or runner.binary.parent) / tool)
            if not Path(binary).exists() and tool == "wineboot" and runner.directory:
                binary = str(runner.directory / "wineboot")
            argv = [binary, *args]
    elif runner.type in PROTON_TYPES:
        if tool == "winetricks":
            # winetricks is a host-side shell script; give it Proton's Wine binaries.
            winetricks = tools.get("winetricks") or "winetricks"
            env["WINEPREFIX"] = str(Path(prefix["path"]) / "pfx")
            env["PATH"] = str((runner.directory or runner.binary.parent) / "files" / "bin") + os.pathsep + env.get("PATH", os.environ.get("PATH", ""))
            argv = [winetricks, *args]
        else:
            argv = [str(runner.binary), "runinprefix", tool, *args]
    else:
        raise EWTError(f"Prefix tools are not supported for {runner.type_label} runners")

    return run_command(argv, env=env, timeout=timeout)


def prefix_display(prefix: dict[str, Any] | None) -> str:
    if not prefix:
        return "(none)"
    return f"{prefix.get('name')} <{prefix.get('path')}>"
