"""Protontricks verb application for Steam Proton games.

Protontricks is never bundled or installed by EloWineTool. These helpers only
build and preview commands when the tool is already present on the host, and
callers must show the preview and ask for confirmation before running them.
"""

from __future__ import annotations

from typing import Any, Iterable

from .launcher import protontricks_launch_argv
from .utils import EWTError, describe_command, run_command
from .winetricks import normalize_verbs


def require_appid(game: dict[str, Any]) -> str:
    """Return a usable Steam app ID for a Protontricks action."""
    appid = str(game.get("steam_appid") or "").strip()
    if not appid or appid == "0":
        raise EWTError(
            f"Game {game.get('name')} needs a Steam app ID for Protontricks"
        )
    return appid


def verbs_command(
    game: dict[str, Any],
    verbs: Iterable[str],
    tools: dict[str, str],
) -> list[str]:
    """Build ``protontricks APPID VERBS...`` without running it."""
    tool = tools.get("protontricks")
    if not tool:
        raise EWTError(
            "protontricks was not found; install Protontricks before using this option"
        )
    return [tool, require_appid(game), *normalize_verbs(verbs)]


def describe_verbs(
    game: dict[str, Any],
    verbs: Iterable[str],
    tools: dict[str, str],
) -> str:
    """Preview a Protontricks verb command."""
    return describe_command(verbs_command(game, verbs, tools))


def describe_launch(
    game: dict[str, Any],
    exe: str | None,
    args: str | None,
    tools: dict[str, str],
) -> str:
    """Preview a ``protontricks-launch`` command."""
    return describe_command(protontricks_launch_argv(game, exe, args, tools))


def apply_verbs(
    game: dict[str, Any],
    verbs: Iterable[str],
    tools: dict[str, str],
    log: Any = None,
    timeout: float = 900,
):
    """Apply verbs through Protontricks after the caller has confirmed them."""
    emit = log or (lambda _message: None)
    argv = verbs_command(game, verbs, tools)
    emit(describe_command(argv))
    proc = run_command(argv, capture=True, timeout=timeout)
    emit((proc.stdout or "") + (proc.stderr or ""))
    return proc
