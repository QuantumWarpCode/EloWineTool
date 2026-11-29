"""Read-only inventory of Steam tools, runtimes and redistributables."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from .utils import appmanifests, parse_vdf, steam_libraries, steam_tool_kind


@dataclass(frozen=True)
class SteamDependency:
    """A Steam app that supports games but is not a game record."""

    appid: str
    name: str
    kind: str
    path: Path

    @property
    def status(self) -> str:
        return "Installed" if self.path.is_dir() else "Manifest only"

    def to_dict(self) -> dict[str, Any]:
        return {
            "appid": self.appid,
            "name": self.name,
            "kind": self.kind,
            "status": self.status,
            "path": str(self.path),
        }


def discover(steam_roots: Sequence[Path] | None = None) -> list[SteamDependency]:
    """List dependency apps from installed Steam app manifests.

    This only reads local manifests. It never changes Steam files and never
    adds these apps to the game library.
    """
    found: dict[tuple[str, str], SteamDependency] = {}
    for manifest in appmanifests(steam_libraries(steam_roots)):
        try:
            data = parse_vdf(manifest)
        except (OSError, ValueError, RecursionError):
            continue
        app = data.get("AppState") or data.get("appstate") or {}
        appid = str(app.get("appid", "")).strip()
        name = str(app.get("name", "")).strip()
        kind = steam_tool_kind(name, appid)
        if not appid or not name or not kind:
            continue
        installdir = str(app.get("installdir", "")).strip()
        path = manifest.parent / "common" / installdir if installdir else manifest.parent
        found.setdefault(
            (appid, str(path)),
            SteamDependency(appid=appid, name=name, kind=kind, path=path),
        )
    return sorted(found.values(), key=lambda item: (item.name.casefold(), item.appid))
