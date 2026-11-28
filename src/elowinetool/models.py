"""Core data models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any


# Wine-based runners share the same launch/prefix commands even though they come
# from different projects (Bottles components, Lutris runners, system Wine, ...).
WINE_TYPES = frozenset({
    "wine", "caffe", "vaniglia", "lutris-wine", "wine-ge", "wine-staging",
    "soda", "protosoda",
})
PROTON_TYPES = frozenset({"proton", "proton-ge"})
PREFIX_TYPES = WINE_TYPES | PROTON_TYPES
EMULATOR_TYPES = frozenset({"dolphin", "ppsspp", "scummvm", "dosbox", "ruffle"})
STEAM_TOOL_TYPES = frozenset({"luxtorpeda", "steamtinkerlaunch"})

RUNNER_TYPES = (
    "wine", "caffe", "vaniglia", "lutris-wine", "wine-ge", "wine-staging",
    "soda", "protosoda", "proton", "proton-ge", "luxtorpeda",
    "steamtinkerlaunch", "lepton", "waydroid", "retroarch", "dolphin", "ppsspp",
    "scummvm", "dosbox", "ruffle", "browser", "native", "steam", "runtime",
)


@dataclass
class Runner:
    id: str
    name: str
    type: str
    binary: Path
    version: str = ""
    source: str = ""
    directory: Path | None = None
    wineserver: Path | None = None
    cores: list[dict[str, Any]] = field(default_factory=list)
    enabled: bool = True
    notes: str = ""
    status: str = "installed"
    recommended: bool = True

    @property
    def installed(self) -> bool:
        """Catalog-only entries are visible but cannot be used until installed."""
        return self.status == "installed"

    @property
    def status_label(self) -> str:
        return "uninstalled" if not self.installed else "installed"

    @property
    def type_label(self) -> str:
        return {
            "wine": "Wine",
            "caffe": "Caffe",
            "vaniglia": "Vaniglia",
            "lutris-wine": "Lutris Wine",
            "wine-ge": "Wine-GE",
            "wine-staging": "Wine Staging",
            "soda": "Soda",
            "protosoda": "ProtoSoda",
            "proton": "Proton",
            "proton-ge": "GE-Proton",
            "luxtorpeda": "Luxtorpeda",
            "steamtinkerlaunch": "SteamTinkerLaunch",
            "lepton": "Lepton",
            "waydroid": "Waydroid",
            "retroarch": "RetroArch",
            "dolphin": "Dolphin",
            "ppsspp": "PPSSPP",
            "scummvm": "ScummVM",
            "dosbox": "DOSBox",
            "ruffle": "Ruffle",
            "browser": "Web Browser",
            "native": "Native Linux",
            "steam": "Steam",
            "runtime": "Runtime",
        }.get(self.type, self.type)

    @property
    def display_name(self) -> str:
        return f"{self.name}" + (f" ({self.version})" if self.version else "")

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        for key in ("binary", "directory", "wineserver"):
            if result[key] is not None:
                result[key] = str(result[key])
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Runner":
        known = {item.name for item in fields(cls)}
        values = {key: value for key, value in data.items() if key in known}
        for key in ("binary", "directory", "wineserver"):
            if values.get(key):
                values[key] = Path(values[key])
            else:
                values[key] = None
        values.setdefault("cores", [])
        values.setdefault("enabled", True)
        values.setdefault("notes", "")
        values.setdefault("status", "installed")
        values.setdefault("recommended", values["status"] == "installed")
        return cls(**values)


ACTION_TYPES = ("copy", "reg", "install", "batch", "note")


@dataclass
class FixRecipe:
    id: str
    name: str
    source: str
    kind: str = "manual"
    description: str = ""
    notes: str = ""
    enabled: bool = True
    reviewed: bool = False
    target: str = "prefix"
    actions: list[dict[str, Any]] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    origin: str = "generated"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FixRecipe":
        known = {item.name for item in fields(cls)}
        values = {key: value for key, value in data.items() if key in known}
        values.setdefault("id", "fix")
        values.setdefault("name", values["id"])
        values.setdefault("source", "")
        values.setdefault("actions", [])
        values.setdefault("tags", [])
        values.setdefault("kind", "manual")
        values.setdefault("description", "")
        values.setdefault("notes", "")
        values.setdefault("enabled", True)
        values.setdefault("reviewed", False)
        values.setdefault("target", "prefix")
        values.setdefault("origin", "generated")
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def ready(self) -> bool:
        return self.enabled and any(a.get("type") in {"copy", "reg", "install", "batch"} for a in self.actions)
