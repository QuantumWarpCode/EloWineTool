"""Run an arbitrary EXE or create a shortcut inside a managed prefix."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any

from .launcher import build_game_command, launch
from .models import PREFIX_TYPES, Runner
from .paths import Paths
from .prefix_templates import require_managed
from .settings import Settings
from .utils import EWTError, describe_command, expand, slugify


def synthetic_game(exe: str, args: str = "", name: str | None = None) -> dict[str, Any]:
    """Validate an EXE and build the minimal game record the launcher expects."""
    path = expand(exe)
    if not path.is_file():
        raise EWTError(f"Executable not found: {path}")
    return {
        "id": "prefix-exe",
        "name": name or path.stem,
        "exe": str(path),
        "args": str(args or ""),
        "env": {},
    }


def _run_game(
    exe: str,
    args: str,
    runner: Runner,
    prefix: dict[str, Any],
    settings: Settings,
    tools: dict[str, str],
    name: str | None = None,
) -> tuple[dict[str, Any], Runner, list[str], dict[str, str], str | None]:
    require_managed(prefix)
    if runner.type not in PREFIX_TYPES:
        raise EWTError("Running an EXE requires a Wine or Proton runner")
    game = synthetic_game(exe, args, name)
    argv, env, cwd = build_game_command(game, runner, prefix, settings, tools)
    return game, runner, argv, env, cwd


def describe_run(
    exe: str,
    args: str,
    runner: Runner,
    prefix: dict[str, Any],
    settings: Settings,
    tools: dict[str, str],
) -> str:
    """Show the command that would run, without starting a process."""
    _game, _runner, argv, env, cwd = _run_game(exe, args, runner, prefix, settings, tools)
    text = describe_command(argv, env)
    return f"{text}\n(working directory: {cwd})" if cwd else text


def run_exe(
    exe: str,
    args: str,
    runner: Runner,
    prefix: dict[str, Any],
    settings: Settings,
    paths: Paths,
    tools: dict[str, str],
    wait: bool = True,
    dry_run: bool = False,
    log_callback: Any = None,
):
    """Launch an arbitrary executable inside a managed prefix."""
    game, runner, _argv, _env, _cwd = _run_game(exe, args, runner, prefix, settings, tools)
    return launch(
        game, runner, prefix, settings, paths, tools,
        wait=wait, dry_run=dry_run, log_callback=log_callback,
    )


def create_shortcut(
    name: str,
    exe: str,
    args: str,
    prefix: dict[str, Any],
    runner_id: str | None,
    paths: Paths,
) -> Path:
    """Create a desktop entry that runs an EXE in a managed prefix."""
    require_managed(prefix)
    clean_name = str(name).strip() or Path(expand(exe)).stem
    synthetic_game(exe, args, clean_name)  # validates the executable
    slug = f"{slugify(prefix['id'])}-{slugify(clean_name)}" or "prefix-exe"
    entry = paths.desktop_dir / f"ewt-{slug}.desktop"
    parts = ["ewt", "prefixes", "run", prefix["id"], str(expand(exe))]
    if args:
        parts.extend(["--args", args])
    if runner_id:
        parts.extend(["--runner", runner_id])
    command = " ".join(shlex.quote(part) for part in parts)
    entry.write_text(
        "\n".join([
            "[Desktop Entry]",
            "Type=Application",
            f"Name={clean_name.replace(chr(10), ' ').replace(chr(13), ' ')}",
            f"Exec={command}",
            "Comment=Run in an EloWineTool-managed prefix",
            "Categories=Game;",
            "Terminal=false",
            "",
        ]),
        encoding="utf-8",
    )
    return entry
