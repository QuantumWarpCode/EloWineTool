"""Winetricks verb discovery, saved verb sets and prefix application."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from typing import Any, Iterable

from .launcher import run_prefix_tool
from .models import Runner
from .settings import Settings
from .store import Store
from .utils import EWTError, describe_command, run_command


@dataclass(frozen=True)
class WinetricksVerb:
    id: str
    category: str
    description: str
    downloadable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "description": self.description,
            "downloadable": self.downloadable,
        }


def parse_verb_list(text: str) -> list[WinetricksVerb]:
    """Parse ``winetricks list-all`` output into searchable verb records."""
    verbs: list[WinetricksVerb] = []
    category = "other"
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("=====") and stripped.endswith("====="):
            category = stripped.strip("= ").strip().lower() or "other"
            continue
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        verb_id, description = parts
        downloadable = "[downloadable]" in description
        description = description.replace("[downloadable]", "").strip()
        verbs.append(WinetricksVerb(verb_id, category, description, downloadable))
    return verbs


def list_verbs(tool: str | None = None) -> list[WinetricksVerb]:
    executable = tool or shutil.which("winetricks")
    if not executable:
        raise EWTError("winetricks was not found; install it with your package manager")
    proc = run_command([executable, "list-all"], capture=True, timeout=60)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise EWTError(f"winetricks list-all failed: {detail or f'exit code {proc.returncode}'}")
    return parse_verb_list(proc.stdout or "")


def normalize_verbs(values: Iterable[str]) -> list[str]:
    """Accept space/comma separated values and remove duplicates deterministically."""
    verbs: list[str] = []
    for item in values:
        for verb in str(item).replace(",", " ").split():
            if verb and verb not in verbs:
                verbs.append(verb)
    if not verbs:
        raise EWTError("Provide at least one winetricks verb")
    return verbs


def save_verb_set(store: Store, name: str, verbs: Iterable[str], notes: str = "") -> dict[str, Any]:
    """Store a reusable verb list as library metadata; no payloads are bundled."""
    clean_name = str(name).strip()
    if not clean_name:
        raise EWTError("Verb set needs a name")
    record = {
        "name": clean_name,
        "verbs": normalize_verbs(verbs),
        "notes": str(notes or ""),
    }
    set_id = store.add_verb_set(record)
    return dict(store.get_verb_set(set_id) or record)


def apply_verbs(
    runner: Runner,
    prefix: dict[str, Any],
    verbs: Iterable[str],
    settings: Settings,
    tools: dict[str, str],
    log=None,
    timeout: float = 900,
):
    """Run winetricks in an existing prefix and return the completed process."""
    emit = log or (lambda _message: None)
    selected = normalize_verbs(verbs)
    proc = run_prefix_tool(
        runner, prefix, "winetricks", selected, settings, tools, timeout=timeout
    )
    emit((proc.stdout or "") + (proc.stderr or ""))
    return proc


def describe_apply(
    prefix: dict[str, Any], verbs: Iterable[str], tool: str = "winetricks"
) -> str:
    """Show what would be run without installing anything."""
    return describe_command(
        [tool, *normalize_verbs(verbs)],
        env={
            "WINEPREFIX": str(prefix.get("path") or ""),
            "WINEARCH": str(prefix.get("arch") or "win64"),
        },
    )
