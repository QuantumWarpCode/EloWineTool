"""Read-only import of owned Steam game metadata.

The Steam Web API key is supplied by the user. It is sent only to Steam as an
``x-webapi-key`` header, is never written to disk, and is never included in an
error message or log line. This module only reads metadata: it does not install,
download, launch, or change anything in Steam.
"""

from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import __version__
from .games import is_game_installed, make_game
from .models import Runner
from .store import Store
from .utils import (
    EWTError,
    appmanifests,
    find_steam_roots,
    is_tool_app,
    parse_vdf,
    steam_libraries,
)

STEAM_API_HOST = "api.steampowered.com"
OWNED_GAMES_URL = f"https://{STEAM_API_HOST}/ISteamUser/GetOwnedGames/v0001/"
API_KEY_URL = "https://steamcommunity.com/dev/apikey"
MAX_OWNED_BYTES = 4 * 1024 * 1024
DEFAULT_TIMEOUT = 15
USER_AGENT = f"EloWineTool/{__version__}"
_STEAM_ID_RE = re.compile(r"^\d{10,20}$")


@dataclass(frozen=True)
class OwnedGame:
    appid: str
    name: str
    playtime_minutes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "appid": self.appid,
            "name": self.name,
            "playtime_minutes": self.playtime_minutes,
        }


@dataclass(frozen=True)
class PlanEntry:
    action: str
    appid: str
    name: str
    installed: bool
    game_id: str | None = None
    game: dict[str, Any] | None = None
    changes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "appid": self.appid,
            "name": self.name,
            "installed": self.installed,
            "game_id": self.game_id,
        }


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects that could carry the API key to another host."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        host = urllib.parse.urlsplit(newurl).hostname
        if host != STEAM_API_HOST:
            raise EWTError("Steam API redirected to an unexpected host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _validate_credentials(api_key: str, steam_id: str) -> tuple[str, str]:
    key = str(api_key or "").strip()
    steamid = str(steam_id or "").strip()
    if not key:
        raise EWTError(
            f"No Steam Web API key provided. Open {API_KEY_URL} in your browser, "
            "request a key, then paste it into EloWineTool."
        )
    if not _STEAM_ID_RE.fullmatch(steamid):
        raise EWTError(
            "SteamID64 must be a decimal account ID. You can find it from your "
            "Steam profile URL or let EloWineTool read it from local Steam data."
        )
    return key, steamid


def fetch_owned_games(
    api_key: str,
    steam_id: str,
    timeout: float = DEFAULT_TIMEOUT,
    opener: Any | None = None,
) -> list[OwnedGame]:
    """Fetch owned-game metadata from Steam without downloading game content."""
    key, steamid = _validate_credentials(api_key, steam_id)
    params = urllib.parse.urlencode({
        "steamid": steamid,
        "format": "json",
        "include_appinfo": "1",
        "include_played_free_games": "1",
    })
    request = urllib.request.Request(
        f"{OWNED_GAMES_URL}?{params}",
        headers={
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "x-webapi-key": key,
        },
        method="GET",
    )
    client = opener or urllib.request.build_opener(_SameHostRedirect())
    try:
        with client.open(request, timeout=timeout) as response:
            payload = response.read(MAX_OWNED_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise EWTError(f"Steam API request failed (HTTP {exc.code})") from None
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError):
        raise EWTError("Could not reach the Steam Web API") from None
    if len(payload) > MAX_OWNED_BYTES:
        raise EWTError("Steam API response was too large to read safely")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise EWTError("Steam API returned invalid JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("response"), dict):
        raise EWTError("Steam API returned an unexpected response")
    games = data["response"].get("games") or []
    if not isinstance(games, list):
        raise EWTError("Steam API returned an unexpected games list")

    owned: list[OwnedGame] = []
    seen: set[str] = set()
    for item in games:
        if not isinstance(item, dict):
            continue
        appid = str(item.get("appid") or "").strip()
        name = str(item.get("name") or "").strip()
        if not appid.isdigit() or not name or appid in seen:
            continue
        if is_tool_app(name, appid):
            continue
        seen.add(appid)
        try:
            minutes = int(item.get("playtime_forever") or 0)
        except (TypeError, ValueError):
            minutes = 0
        owned.append(OwnedGame(appid=appid, name=name, playtime_minutes=minutes))
    return owned


def detect_steam_id() -> str | None:
    """Suggest the most recently used SteamID64 from local Steam client data."""
    roots = list(find_steam_roots())
    extra = Path.home() / ".steam/root"
    if extra.is_dir() and extra not in roots:
        roots.append(extra)
    best: tuple[int, str] | None = None
    for root in roots:
        loginusers = root / "loginusers.vdf"
        if not loginusers.is_file():
            continue
        try:
            data = parse_vdf(loginusers)
        except (OSError, ValueError, RecursionError):
            continue
        wrapper = data.get("loginusers.vdf") or data.get("LoginUsers.vdf") or {}
        users = data.get("users") or (wrapper.get("users") if isinstance(wrapper, dict) else None) or {}
        if not isinstance(users, dict):
            continue
        for steamid, account in users.items():
            candidate = str(steamid)
            if not _STEAM_ID_RE.fullmatch(candidate) or not isinstance(account, dict):
                continue
            try:
                timestamp = int(account.get("Timestamp") or 0)
            except (TypeError, ValueError):
                timestamp = 0
            if best is None or timestamp > best[0]:
                best = (timestamp, candidate)
    return best[1] if best else None


def local_installed_appids() -> set[str]:
    """Return Steam app IDs that have a local appmanifest."""
    appids: set[str] = set()
    for manifest in appmanifests(steam_libraries()):
        try:
            data = parse_vdf(manifest)
        except (OSError, ValueError, RecursionError):
            continue
        app = data.get("AppState") or data.get("appstate") or {}
        if not isinstance(app, dict):
            continue
        appid = str(app.get("appid") or "").strip()
        name = str(app.get("name") or "").strip()
        if appid.isdigit() and not is_tool_app(name, appid):
            appids.add(appid)
    return appids


def _steam_runner_id(runners: Iterable[Runner]) -> str | None:
    return next((runner.id for runner in runners if runner.type == "steam"), None)


def build_owned_plan(
    store: Store,
    owned: Sequence[OwnedGame],
    runners: Iterable[Runner] = (),
    installed_appids: set[str] | None = None,
) -> list[PlanEntry]:
    """Build a previewable plan without changing store state."""
    if installed_appids is None:
        discovered = local_installed_appids()
        trust_install_state = bool(discovered)
    else:
        discovered = set(installed_appids)
        trust_install_state = True
    installed = discovered
    runner_id = _steam_runner_id(runners)
    by_appid: dict[str, dict[str, Any]] = {}
    for game in store.games().values():
        appid = str(game.get("steam_appid") or "").strip()
        if appid and appid not in by_appid:
            by_appid[appid] = game

    plan: list[PlanEntry] = []
    seen: set[str] = set()
    for item in owned:
        if item.appid in seen:
            continue
        seen.add(item.appid)
        is_installed = item.appid in installed
        existing = by_appid.get(item.appid)
        if existing:
            changes: dict[str, Any] = {}
            current = is_game_installed(existing)
            if is_installed and not current:
                changes["installed"] = True
            elif not is_installed and current and trust_install_state:
                changes["installed"] = False
            if changes:
                plan.append(PlanEntry(
                    action="update", appid=item.appid, name=existing["name"],
                    installed=is_installed, game_id=existing["id"], changes=changes,
                ))
            continue
        game = make_game(
            item.name,
            runner_id=runner_id,
            source="steam-owned",
            steam_appid=item.appid,
            launch_via_steam=True,
            installed=is_installed,
            notes=(
                "Steam library metadata; installed locally"
                if is_installed else
                "Steam library metadata; not installed locally"
            ),
        )
        plan.append(PlanEntry(
            action="create", appid=item.appid, name=item.name,
            installed=is_installed, game=game,
        ))
    return plan


def apply_owned_plan(store: Store, plan: Sequence[PlanEntry]) -> tuple[int, int]:
    """Apply a previewed plan to EloWineTool state only."""
    created = updated = 0
    with store.transaction():
        for entry in plan:
            if entry.action == "create" and entry.game is not None:
                store.add_game(entry.game)
                created += 1
            elif entry.action == "update" and entry.game_id and entry.changes:
                store.update_game(entry.game_id, entry.changes)
                updated += 1
    return created, updated


def format_owned_plan(
    plan: Sequence[PlanEntry],
    owned_count: int,
    *,
    applied: bool = False,
    limit: int = 30,
) -> str:
    """Return a short, readable preview of an owned-games import."""
    not_installed = sum(1 for entry in plan if not entry.installed)
    lines = [f"Steam library metadata: {owned_count} owned game(s)"]
    if owned_count == 0:
        lines.append(
            "Steam returned no owned games. Check that game details are public "
            "on your Steam profile."
        )
    else:
        lines.append(
            f"Changes: {len(plan)} ({not_installed} not installed locally)"
        )
        for entry in plan[:limit]:
            verb = "Add" if entry.action == "create" else "Update"
            state = "installed" if entry.installed else "not installed"
            lines.append(f"  {verb}: {entry.name} (appid {entry.appid}, {state})")
        if len(plan) > limit:
            lines.append(f"  ... and {len(plan) - limit} more")
    if applied:
        lines.append("Steam library metadata was saved to EloWineTool.")
    else:
        lines.append("Preview only; nothing was changed.")
    lines.append("Read-only Steam metadata; no installs, downloads or Steam writes.")
    return "\n".join(lines)
