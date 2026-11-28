"""Portable prefix backup archives with preview, backup and confirmation.

Archives are written only to a user-chosen location outside the repository.
Restore only targets EloWineTool-managed prefixes, validates every archive
member, and moves any existing prefix directory aside before extracting.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tarfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .config_bridge import backup_file
from .prefix_health import dir_size, human_size
from .prefix_templates import require_managed
from .utils import EWTError, expand, now_iso

FORMAT = "elowinetool-prefix-backup"
VERSION = 1
MARKER = "ewt-backup.json"
PREFIX_JSON = "prefix.json"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _assert_target(target: Path, prefix_root: Path | None = None) -> Path:
    resolved = target.resolve()
    repo = _repo_root().resolve()
    if resolved == repo or repo in resolved.parents:
        raise EWTError("Refusing to write a prefix backup inside the repository")
    if prefix_root:
        root = prefix_root.resolve()
        if root == resolved or root in resolved.parents:
            raise EWTError("Refusing to write a backup inside the prefix directory")
    if not resolved.parent.is_dir():
        raise EWTError(f"Backup directory does not exist: {resolved.parent}")
    return resolved


def describe_export(
    prefix: dict[str, Any],
    target: Path,
    include_files: bool,
) -> str:
    """Preview an export without creating the archive."""
    root = expand(prefix["path"])
    lines = [
        f"Backup prefix {prefix['name']} ({prefix['id']})",
        f"  archive: {target}",
        f"  prefix files: {'included' if include_files else 'metadata only'}",
    ]
    if include_files and root.is_dir():
        size, count = dir_size(root)
        lines.append(f"  approximately {human_size(size)} across {count} file(s)")
    lines.append("The repository is never used as a backup destination.")
    return "\n".join(lines)


def export_prefix(
    prefix: dict[str, Any],
    target: Path,
    include_files: bool = False,
    confirm: Callable[[str], bool] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Write a .tar.gz backup to a user-chosen location."""
    emit = log or (lambda _message: None)
    resolved = _assert_target(target, expand(prefix["path"]) if include_files else None)
    if include_files:
        require_managed(prefix)
    preview = describe_export(prefix, resolved, include_files)
    if confirm is not None and not confirm(preview):
        emit("Prefix backup cancelled")
        return {}
    existing_backup = backup_file(resolved) if resolved.exists() else None
    marker = {
        "format": FORMAT, "version": VERSION, "created_at": now_iso(),
        "prefix_id": prefix.get("id"), "prefix_name": prefix.get("name"),
        "include_files": include_files,
    }
    temp = resolved.with_name(f"{resolved.name}.ewt-tmp")
    root = expand(prefix["path"])
    count = 0
    try:
        with tarfile.open(temp, "w:gz") as archive:
            marker_bytes = json.dumps(marker, indent=2).encode("utf-8")
            info = tarfile.TarInfo(MARKER)
            info.size = len(marker_bytes)
            archive.addfile(info, io.BytesIO(marker_bytes))
            record = json.dumps(prefix, indent=2).encode("utf-8")
            info = tarfile.TarInfo(PREFIX_JSON)
            info.size = len(record)
            archive.addfile(info, io.BytesIO(record))
            if include_files and root.is_dir():
                for file in sorted(root.rglob("*")):
                    if file.is_symlink() or not file.is_file():
                        continue
                    relative = file.relative_to(root).as_posix()
                    archive.add(file, arcname=f"prefix/{relative}", recursive=False)
                    count += 1
        os.replace(temp, resolved)
    finally:
        if temp.exists():
            temp.unlink()
    emit(
        f"Exported prefix {prefix['name']} to {resolved}"
        + (f" ({count} file(s))" if include_files else " (metadata only)")
        + (f"; backup: {existing_backup.name}" if existing_backup else "")
    )
    return {
        "path": str(resolved), "include_files": include_files, "files": count,
        "backup": str(existing_backup) if existing_backup else None,
    }


def _safe_members(archive: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members: list[tarfile.TarInfo] = []
    for member in archive.getmembers():
        if not (member.isfile() or member.isdir()):
            continue
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts:
            raise EWTError(f"Unsafe path in backup archive: {member.name}")
        members.append(member)
    return members


def read_archive(path: Path) -> dict[str, Any]:
    """Validate and describe a backup archive without extracting it."""
    archive_path = expand(path)
    if not archive_path.is_file():
        raise EWTError(f"Backup archive not found: {archive_path}")
    try:
        with tarfile.open(archive_path, "r:gz") as archive:
            members = _safe_members(archive)
            try:
                handle = archive.extractfile(MARKER)
            except KeyError as exc:
                raise EWTError("Backup archive has no EloWineTool marker") from exc
            if handle is None:
                raise EWTError("Backup archive marker is unreadable")
            marker = json.loads(handle.read().decode("utf-8"))
            try:
                record_handle = archive.extractfile(PREFIX_JSON)
            except KeyError as exc:
                raise EWTError("Backup archive has no prefix record") from exc
            record = json.loads(record_handle.read().decode("utf-8")) if record_handle else {}
    except (tarfile.TarError, ValueError, UnicodeDecodeError) as exc:
        raise EWTError(f"Invalid backup archive: {exc}") from exc
    if marker.get("format") != FORMAT or marker.get("version") != VERSION:
        raise EWTError("Unsupported backup archive format or version")
    if not isinstance(record, dict) or not record.get("id"):
        raise EWTError("Backup archive prefix record is invalid")
    return {
        "path": str(archive_path), "marker": marker, "prefix": record,
        "files": [item.name for item in members if item.isfile() and item.name.startswith("prefix/")],
    }


def describe_restore(info: dict[str, Any], target: dict[str, Any]) -> str:
    """Preview a restore without changing anything."""
    marker = info["marker"]
    return "\n".join([
        f"Restore prefix backup from {info['path']}",
        f"  archive prefix: {marker.get('prefix_name')} ({marker.get('prefix_id')})",
        f"  target prefix: {target['name']} ({target['id']})",
        f"  files: {len(info['files'])}"
        + (" (metadata only)" if not marker.get("include_files") else ""),
        f"  existing directory: {expand(target['path'])}",
        "The existing prefix directory is moved to a timestamped .bak sibling first.",
    ])


def restore_prefix(
    info: dict[str, Any],
    target: dict[str, Any],
    store: Any,
    confirm: Callable[[str], bool] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Restore a validated backup into a managed prefix."""
    emit = log or (lambda _message: None)
    require_managed(target)
    preview = describe_restore(info, target)
    if confirm is not None and not confirm(preview):
        emit("Prefix restore cancelled")
        return {}
    root = expand(target["path"])
    moved: Path | None = None
    if root.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        moved = root.with_name(f"{root.name}.ewt-{stamp}.bak")
        root.rename(moved)
    state_backup = backup_file(store.paths.state_file)
    try:
        if info["files"]:
            root.mkdir(parents=True, exist_ok=True)
            with tarfile.open(info["path"], "r:gz") as archive:
                for member in _safe_members(archive):
                    if not member.isfile() or not member.name.startswith("prefix/"):
                        continue
                    relative = PurePosixPath(member.name).relative_to("prefix")
                    destination = root.joinpath(*relative.parts)
                    if not destination.resolve().is_relative_to(root.resolve()):
                        raise EWTError(f"Unsafe restore path: {member.name}")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    source = archive.extractfile(member)
                    if source is None:
                        continue
                    with source, destination.open("wb") as handle:
                        shutil.copyfileobj(source, handle)
        record = dict(info["prefix"])
        record.pop("id", None)
        updated = store.update_prefix(target["id"], record)
    except Exception:
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
        if moved and moved.exists():
            moved.rename(root)
        raise
    emit(
        f"Restored prefix {target['name']} from {Path(info['path']).name}"
        + (f"; previous directory: {moved.name}" if moved else "")
        + f"; library backup: {state_backup.name}"
    )
    return {
        "prefix": dict(updated), "moved_directory": str(moved) if moved else None,
        "state_backup": str(state_backup),
    }
