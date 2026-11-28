"""Discover installed Windows programs inside a Wine/Proton prefix.

Registry parsing is deliberately tolerant: Wine's text registry is not a
standard Windows hive, so only clearly-formed Uninstall keys are used. The
module never changes the prefix or any external configuration.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from .games import make_game
from .prefixes import prefix_paths
from .utils import slugify

_UNINSTALL_KEY = re.compile(r"^\[(.+)\]$")
_VALUE = re.compile(r'^"([^"]+)"\s*=\s*"(.*)"\s*$')
_SKIP_DIRS = frozenset({
    "common files", "microsoft", "windows", "internet explorer", "windows nt",
    "windows mail", "microsoft.net", "msbuild", "reference assemblies",
})


def _unescape(value: str) -> str:
    return value.replace('\\\\', '\\').replace('\\"', '"')


def parse_registry_uninstall(text: str) -> list[dict[str, str]]:
    """Extract displayed programs from Wine's text registry export."""
    records: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        key_match = _UNINSTALL_KEY.match(line)
        if key_match:
            parts = key_match.group(1).replace("\\\\", "\\").split("\\")
            if len(parts) >= 2 and parts[-2].casefold() == "uninstall":
                current = {"registry_key": parts[-1]}
                records.append(current)
            else:
                current = None
            continue
        if current is None:
            continue
        value_match = _VALUE.match(line)
        if value_match:
            current[value_match.group(1).casefold()] = _unescape(value_match.group(2))
    return [
        record for record in records
        if record.get("displayname")
    ]


def _registry_records(root: Path) -> list[tuple[dict[str, str], Path | None]]:
    found: list[tuple[dict[str, str], Path | None]] = []
    for name in ("system.reg", "user.reg"):
        file = root / name
        if not file.is_file():
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for record in parse_registry_uninstall(text):
            location = record.get("installlocation") or ""
            candidate = Path(location.replace("\\", "/")) if location else None
            found.append((record, candidate))
    return found


def _directory_records(drive_c: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    roots = [
        drive_c / "Program Files",
        drive_c / "Program Files (x86)",
        drive_c / "Programs",
    ]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir() or child.name.casefold() in _SKIP_DIRS:
                continue
            executables = _executables(child)
            if not executables:
                continue
            found.append({
                "name": child.name,
                "location": str(child),
                "exe_candidates": [str(item) for item in executables[:5]],
            })
    return found


def _executables(directory: Path) -> list[Path]:
    results: list[Path] = []
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return results
    for entry in entries:
        if entry.is_file() and entry.suffix.casefold() == ".exe":
            results.append(entry)
    if not results:
        for entry in entries:
            if not entry.is_dir():
                continue
            try:
                nested = sorted(item for item in entry.iterdir()
                                if item.is_file() and item.suffix.casefold() == ".exe")
            except OSError:
                continue
            results.extend(nested[:3])
    return results


def scan_programs(prefix: dict[str, Any]) -> list[dict[str, Any]]:
    """Return local program records for one prefix (read-only)."""
    paths = prefix_paths(prefix)
    root = paths["prefix"]
    results: list[dict[str, Any]] = []
    for record, location in _registry_records(root):
        candidates: list[str] = []
        if location and location.exists():
            if location.is_dir():
                candidates = [str(item) for item in _executables(location)[:5]]
            elif location.is_file():
                candidates = [str(location)]
        results.append({
            "id": slugify(record.get("registry_key") or record["displayname"]),
            "name": record["displayname"],
            "version": record.get("displayversion", ""),
            "source": "registry",
            "location": record.get("installlocation", ""),
            "exe_candidates": candidates,
            "prefix_id": prefix.get("id", ""),
        })
    known = {item["id"] for item in results}
    for record in _directory_records(paths["drive_c"]):
        identifier = slugify(record["name"])
        if identifier in known:
            continue
        known.add(identifier)
        results.append(dict(record, id=identifier, version="", source="directory",
                            prefix_id=prefix.get("id", "")))
    return sorted(results, key=lambda item: item["name"].casefold())


def program_game(
    program: dict[str, Any],
    prefix: dict[str, Any],
    runner_id: str | None = None,
) -> dict[str, Any]:
    """Build an unsaved game record for one discovered program."""
    candidates = program.get("exe_candidates") or []
    if not candidates:
        raise ValueError("Program has no executable candidate to launch")
    return make_game(
        str(program["name"]), runner_id=runner_id or prefix.get("runner_id"),
        exe=str(candidates[0]), source="program-inventory",
        prefix_id=prefix.get("id"),
        notes=f"Discovered in prefix {prefix.get('name', '')}",
    )


def describe_programs(programs: Iterable[dict[str, Any]]) -> str:
    """Render discovered programs for CLI output."""
    lines = ["Installed programs (read-only):"]
    items = list(programs)
    if not items:
        lines.append("  No programs detected in this prefix.")
    for item in items:
        location = item.get("location") or "(location unknown)"
        lines.append(
            f"  {item['id']}: {item['name']}"
            + (f" {item['version']}" if item.get("version") else "")
            + f" [{item['source']}] {location}"
        )
    return "\n".join(lines)
