"""Relevance rules for the per-game settings editor.

The GUI shows only the fields that can affect the selected runner. Fields that
are hidden keep their stored values; this module only controls visibility.
"""

from __future__ import annotations

from typing import Any

from .models import EMULATOR_TYPES, PREFIX_TYPES, PROTON_TYPES, STEAM_TOOL_TYPES, WINE_TYPES

# Fields every game can use, whatever its runner.
BASE_FIELDS = frozenset({
    "name", "kind", "path", "runner_id", "args", "workdir",
    "env", "cover", "source", "notes",
})

# Sources whose metadata normally describes a handoff rather than a local
# executable managed by EloWineTool.
HANDOFF_SOURCES = frozenset({
    "command", "launcher", "lutris", "official-launcher", "prism-instance",
})

_WRAPPER_RUNNERS = frozenset({
    *WINE_TYPES, *PROTON_TYPES, *STEAM_TOOL_TYPES, *EMULATOR_TYPES,
    "native", "browser", "retroarch", "runtime",
})


def _source(game: dict[str, Any]) -> str:
    return str(game.get("source") or "").strip().lower()


def is_steam_game(game: dict[str, Any], runner_type: str | None) -> bool:
    """Whether Steam app metadata is relevant to this game.

    A game is Steam-managed when it is imported from Steam, uses a Steam
    runner/tool or Proton compatibility tool, has an app ID, or explicitly hands
    launch back to Steam. Plain Wine/retro emulators without that metadata are
    not included.
    """
    appid = str(game.get("steam_appid") or "").strip()
    return (
        runner_type in {"steam", *STEAM_TOOL_TYPES, *PROTON_TYPES}
        or bool(game.get("launch_via_steam"))
        or "steam" in _source(game)
        or bool(appid and appid != "0")
    )


def relevant_game_fields(
    game: dict[str, Any] | None = None,
    runner_type: str | None = None,
) -> frozenset[str]:
    """Return editor field keys relevant to ``game`` and ``runner_type``."""
    game = game or {}
    fields = set(BASE_FIELDS)

    if runner_type in PREFIX_TYPES:
        fields.update({"prefix_id", "wrapper_gamemode", "wrapper_mangohud"})
    if runner_type in WINE_TYPES:
        fields.add("wrapper_gamescope")
    if runner_type in PROTON_TYPES:
        fields.update({"umu_gameid", "wrapper_gamescope"})
    if runner_type == "retroarch":
        fields.add("core_id")
    if runner_type == "waydroid":
        fields.add("waydroid_package")
    if runner_type == "lepton":
        fields.add("lepton_context")

    steam = is_steam_game(game, runner_type)
    if steam:
        fields.update({"steam_appid", "launch_via_steam"})
    if runner_type in PROTON_TYPES and steam:
        fields.update({"protontricks", "protontricks_verbs"})

    if game.get("launch_command") or _source(game) in HANDOFF_SOURCES:
        fields.add("launch_command")

    if runner_type in _WRAPPER_RUNNERS:
        fields.update({"gamescope_args", "wrapper_gamemode", "wrapper_mangohud"})
    if runner_type in _WRAPPER_RUNNERS or steam:
        fields.add("wrapper_gamescope")
    if "wrapper_gamescope" in fields:
        fields.add("controller")

    return frozenset(fields)
