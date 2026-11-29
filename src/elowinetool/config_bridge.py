"""Previewable, backed-up writes to configuration files owned by other tools."""

from __future__ import annotations

import difflib
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from .utils import EWTError, atomic_write_text

Log = Callable[[str], None]
Confirm = Callable[[str], bool]


@dataclass(frozen=True)
class FileChange:
    """One proposed text replacement."""

    path: Path
    before: str
    after: str
    label: str = ""

    @property
    def changed(self) -> bool:
        return self.before != self.after

    def preview(self) -> str:
        diff = difflib.unified_diff(
            self.before.splitlines(keepends=True),
            self.after.splitlines(keepends=True),
            fromfile=f"a/{self.path.name}",
            tofile=f"b/{self.path.name}",
            lineterm="",
        )
        heading = f"{self.label or self.path.name} ({self.path})"
        return "\n".join([heading, *diff])


@dataclass
class WriteReport:
    backups: list[Path] = field(default_factory=list)
    updated: list[Path] = field(default_factory=list)
    cancelled: bool = False


def _combine_changes(changes: Iterable[FileChange]) -> list[FileChange]:
    """Collapse multiple edits to one file into a single safe write."""
    combined: dict[Path, FileChange] = {}
    for change in changes:
        if not change.changed:
            continue
        previous = combined.get(change.path)
        if previous is None:
            combined[change.path] = change
        elif previous.after == change.before:
            combined[change.path] = FileChange(
                change.path, previous.before, change.after,
                change.label or previous.label,
            )
        else:
            raise EWTError(f"Conflicting changes for {change.path}")
    return list(combined.values())


def preview_changes(changes: Iterable[FileChange]) -> str:
    """Render all real changes as one readable diff."""
    active = _combine_changes(changes)
    return "\n\n".join(change.preview() for change in active)


def _backup_path(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    return path.with_name(f"{path.name}.ewt-{stamp}.bak")


def backup_file(path: Path) -> Path:
    """Copy a config file to a timestamped sibling backup."""
    target = _backup_path(path)
    shutil.copy2(path, target)
    return target


def backup_if_exists(path: Path) -> Path | None:
    """Back up a file only when it already exists."""
    return backup_file(path) if path.is_file() else None


def apply_changes(
    changes: Iterable[FileChange],
    confirm: Confirm | None = None,
    log: Log | None = None,
) -> WriteReport:
    """Back up and write each changed file after an explicit confirmation."""
    emit = log or (lambda _message: None)
    active = _combine_changes(changes)
    if not active:
        emit("No configuration changes to apply")
        return WriteReport()
    if confirm is not None and not confirm(preview_changes(active)):
        emit("Configuration write cancelled")
        return WriteReport(cancelled=True)

    report = WriteReport()
    for change in active:
        backup = backup_file(change.path)
        mode = change.path.stat().st_mode
        atomic_write_text(change.path, change.after)
        change.path.chmod(mode)
        report.backups.append(backup)
        report.updated.append(change.path)
        emit(f"Updated {change.path.name}; backup: {backup.name}")
    return report
