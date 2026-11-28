"""Previewable, backed-up edits to Steam Launch Options."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Mapping, Sequence

from .config_bridge import FileChange, WriteReport, apply_changes, preview_changes
from .utils import _replace_vdf_app_value, steam_userdata_configs

Confirm = Callable[[str], bool]


def propose_mapping_changes(
    mapping: Mapping[str, str],
    roots: Sequence[Path] | None = None,
) -> list[FileChange]:
    """Build one backed-up change per config for several Steam apps at once."""
    changes: list[FileChange] = []
    for config in steam_userdata_configs(roots):
        try:
            before = config.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        after = before
        updated: list[str] = []
        for appid, options in mapping.items():
            candidate = _replace_vdf_app_value(after, str(appid), "LaunchOptions", str(options))
            if candidate is not None and candidate != after:
                after = candidate
                updated.append(str(appid))
        if updated:
            changes.append(FileChange(
                config, before, after,
                label=f"Steam apps {', '.join(updated)}",
            ))
    return changes


def propose_changes(
    appid: str,
    options: str,
    roots: Sequence[Path] | None = None,
) -> list[FileChange]:
    """Build one-backed-up change per localconfig.vdf that contains the app."""
    return propose_mapping_changes({str(appid): str(options)}, roots)


def apply_options(
    appid: str,
    options: str,
    confirm: Confirm,
    roots: Sequence[Path] | None = None,
    log: Callable[[str], None] | None = None,
) -> WriteReport:
    """Apply Launch Options after showing a diff and taking explicit confirmation."""
    return apply_changes(propose_changes(appid, options, roots), confirm=confirm, log=log)


def dry_run(
    appid: str, options: str, roots: Sequence[Path] | None = None
) -> str:
    return preview_changes(propose_changes(appid, options, roots))
