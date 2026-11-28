"""View and manage Wine drive mappings inside managed prefixes.

Every change is previewed, backed up and confirmed before a symlink is touched.
Externally owned prefixes are never modified.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .prefix_templates import require_managed
from .prefixes import prefix_paths
from .utils import EWTError, expand

RESERVED_LETTERS = frozenset({"c"})


def _dosdevices(prefix: dict[str, Any]) -> Path:
    return prefix_paths(prefix)["prefix"] / "dosdevices"


def list_drives(prefix: dict[str, Any]) -> list[dict[str, Any]]:
    """Return drive mappings visible in a prefix (read-only)."""
    root = _dosdevices(prefix)
    if not root.is_dir():
        return []
    drives: list[dict[str, Any]] = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return []
    for entry in entries:
        if len(entry.name) != 2 or not entry.name.endswith(":"):
            continue
        letter = entry.name[0].upper()
        target = ""
        try:
            if entry.is_symlink():
                target = str(entry.readlink())
        except OSError:
            target = ""
        resolved = None
        try:
            resolved = str(entry.resolve(strict=False))
        except OSError:
            pass
        drives.append({
            "letter": letter, "path": str(entry), "target": target,
            "resolved": resolved or "", "exists": bool(resolved and Path(resolved).exists()),
            "reserved": letter.lower() in RESERVED_LETTERS,
        })
    return sorted(drives, key=lambda item: item["letter"])


def _letter(value: str) -> str:
    letter = str(value).strip().rstrip(":").upper()
    if len(letter) != 1 or not letter.isalpha():
        raise EWTError("Drive letter must be a single letter A-Z")
    return letter


def propose_add(prefix: dict[str, Any], letter: str, target: str) -> dict[str, Any]:
    """Validate and describe a new drive mapping without writing it."""
    require_managed(prefix)
    name = _letter(letter)
    if name.lower() in RESERVED_LETTERS:
        raise EWTError("C: is reserved for the prefix's drive_c directory")
    destination = _dosdevices(prefix) / f"{name.lower()}:"
    raw = str(target).strip()
    if not raw:
        raise EWTError("Drive target cannot be empty")
    source = Path(raw)
    if not source.exists():
        raise EWTError(f"Drive target does not exist: {source}")
    existing = destination.readlink() if destination.is_symlink() else None
    return {
        "action": "add", "prefix_id": prefix["id"], "letter": name,
        "link": str(destination), "target": str(source.resolve()),
        "previous": str(existing) if existing else None,
    }


def propose_remove(prefix: dict[str, Any], letter: str) -> dict[str, Any]:
    """Validate and describe a drive mapping removal without writing it."""
    require_managed(prefix)
    name = _letter(letter)
    if name.lower() in RESERVED_LETTERS:
        raise EWTError("C: is reserved for the prefix's drive_c directory")
    destination = _dosdevices(prefix) / f"{name.lower()}:"
    if not destination.is_symlink():
        raise EWTError(f"No drive mapping for {name}:")
    return {
        "action": "remove", "prefix_id": prefix["id"], "letter": name,
        "link": str(destination),
        "previous": str(destination.readlink()),
        "target": None,
    }


def describe_change(proposal: dict[str, Any]) -> str:
    """Render a drive change preview."""
    lines = [
        f"Drive {proposal['letter']}: in prefix {proposal['prefix_id']}",
        f"  link: {proposal['link']}",
        f"  before: {proposal.get('previous') or '(absent)'}",
        f"  after: {proposal.get('target') or '(absent)'}",
        "No other files are changed.",
    ]
    return "\n".join(lines)


def _backup_link(link: Path, previous: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = link.with_name(f"{link.name}.ewt-{stamp}.bak")
    backup.write_text(previous + "\n", encoding="utf-8")
    return backup


def apply_change(
    proposal: dict[str, Any],
    confirm: Callable[[str], bool] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Back up and apply a validated drive change after confirmation."""
    emit = log or (lambda _message: None)
    preview = describe_change(proposal)
    if confirm is not None and not confirm(preview):
        emit("Drive change cancelled")
        return {}
    link = Path(proposal["link"])
    if not link.parent.is_dir():
        link.parent.mkdir(parents=True, exist_ok=True)
    previous = proposal.get("previous") or ""
    backup = _backup_link(link, previous) if link.is_symlink() or link.exists() else None
    if proposal["action"] == "remove":
        link.unlink()
    else:
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(expand(proposal["target"]))
    emit(
        f"{proposal['action'].capitalize()}d drive {proposal['letter']}:"
        + (f"; backup: {backup.name}" if backup else "")
    )
    return {"proposal": proposal, "backup": str(backup) if backup else None}


def describe_drives(drives: list[dict[str, Any]]) -> str:
    """Render drive mappings for CLI output."""
    lines = ["Drive mappings (read-only):"]
    if not drives:
        lines.append("  No dosdevices mappings found.")
    for drive in drives:
        lines.append(
            f"  {drive['letter']}: -> {drive['target'] or '(unknown)'}"
            + ("" if drive["exists"] else " [target missing]")
            + (" [reserved]" if drive["reserved"] else "")
        )
    return "\n".join(lines)
