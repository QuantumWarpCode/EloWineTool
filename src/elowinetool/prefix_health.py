"""Read-only health diagnostics for Wine/Proton prefixes.

Nothing in this module writes, installs or repairs anything. It only inspects
prefix metadata and files on disk, then reports what it finds.
"""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import PREFIX_TYPES, Runner
from .prefix_fields import prefix_config
from .prefixes import prefix_paths
from .utils import expand

OK = "ok"
INFO = "info"
WARNING = "warning"
ERROR = "error"
STATUSES = (OK, INFO, WARNING, ERROR)


@dataclass(frozen=True)
class HealthCheck:
    """One read-only observation about a prefix."""

    id: str
    label: str
    status: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id, "label": self.label,
            "status": self.status, "detail": self.detail,
        }


def human_size(size: int) -> str:
    """Render a byte count for a report line."""
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"  # pragma: no cover - loop always returns


def _dir_size(path: Path) -> tuple[int, int]:
    """Return (total bytes, file count), tolerating unreadable entries."""
    total = 0
    count = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def _drive_letters(root: Path) -> list[str]:
    """List Wine drive symlinks in the prefix's dosdevices directory."""
    dosdevices = root / "dosdevices"
    if not dosdevices.is_dir():
        return []
    letters: list[str] = []
    try:
        entries = list(dosdevices.iterdir())
    except OSError:
        return []
    for entry in entries:
        if entry.name.endswith(":") and len(entry.name) == 2:
            letters.append(entry.name[0].upper())
    return sorted(letters)


def _shortcut_report(prefix_id: str, desktop_dir: Path | None) -> tuple[list[str], list[str]]:
    """Find EloWineTool shortcuts for a prefix and check their EXE targets."""
    if not desktop_dir or not desktop_dir.is_dir():
        return [], []
    valid: list[str] = []
    broken: list[str] = []
    try:
        entries = sorted(desktop_dir.glob("ewt-*.desktop"))
    except OSError:
        return [], []
    expected = ["ewt", "prefixes", "run", prefix_id]
    for entry in entries:
        try:
            text = entry.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        command = next(
            (line[5:] for line in text.splitlines() if line.startswith("Exec=")), ""
        )
        try:
            parts = shlex.split(command)
        except ValueError:
            continue
        if len(parts) < 5 or parts[:4] != expected:
            continue
        target = expand(parts[4])
        (valid if target.is_file() else broken).append(entry.name)
    return valid, broken


def collect_health(
    prefix: dict[str, Any],
    runners: list[Runner],
    desktop_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a read-only health report for one prefix."""
    paths = prefix_paths(prefix)
    root = paths["prefix"]
    config = prefix_config(prefix)
    checks: list[HealthCheck] = []

    # Prefix directory and initialization state.
    if not root.exists():
        checks.append(HealthCheck(
            "directory", "Prefix directory", ERROR, f"Missing: {root}",
        ))
    elif not root.is_dir():
        checks.append(HealthCheck(
            "directory", "Prefix directory", ERROR, f"Not a directory: {root}",
        ))
    else:
        owned = prefix.get("external")
        checks.append(HealthCheck(
            "directory", "Prefix directory", INFO if owned else OK,
            (f"Externally owned; EloWineTool will not modify it: {root}" if owned
             else f"Present: {root}"),
        ))
        size, count = _dir_size(root)
        checks.append(HealthCheck(
            "disk", "Disk usage", INFO,
            f"{human_size(size)} across {count} file(s)",
        ))

    if not paths["drive_c"].is_dir():
        checks.append(HealthCheck(
            "drive_c", "Wine drive C:", WARNING,
            "drive_c is missing; the prefix may be uninitialized",
        ))
    else:
        checks.append(HealthCheck(
            "drive_c", "Wine drive C:", OK, str(paths["drive_c"]),
        ))
        if paths["syswow64"].is_dir():
            checks.append(HealthCheck(
                "architecture", "Architecture", OK,
                f"{prefix.get('arch', 'win64')} (system32 and syswow64 present)",
            ))
        else:
            checks.append(HealthCheck(
                "architecture", "Architecture", INFO,
                f"{prefix.get('arch', 'win64')} (syswow64 not present; "
                "common in newly created prefixes)",
            ))

    # Runner health.
    runner_id = prefix.get("runner_id")
    if not runner_id:
        checks.append(HealthCheck(
            "runner", "Runner", WARNING, "No runner is configured for this prefix",
        ))
    else:
        runner = next((item for item in runners if item.id == runner_id), None)
        if not runner:
            checks.append(HealthCheck(
                "runner", "Runner", ERROR, f"Configured runner {runner_id!r} was not found",
            ))
        elif not runner.installed:
            checks.append(HealthCheck(
                "runner", "Runner", WARNING, f"{runner.name} is not installed",
            ))
        elif not runner.enabled:
            checks.append(HealthCheck(
                "runner", "Runner", WARNING, f"{runner.name} is disabled",
            ))
        elif runner.type not in PREFIX_TYPES:
            checks.append(HealthCheck(
                "runner", "Runner", WARNING,
                f"{runner.name} is a {runner.type} runner and cannot own a Wine prefix",
            ))
        else:
            version = f" {runner.version}" if runner.version else ""
            checks.append(HealthCheck(
                "runner", "Runner", OK, f"{runner.name}{version} ({runner.type_label})",
            ))

    # Components installed inside the prefix. Absence is only a hint: Wine can
    # also use system-provided Gecko/Mono packages.
    if paths["drive_c"].is_dir():
        mono = paths["windows"] / "mono"
        gecko = paths["windows"] / "system32" / "gecko"
        components = []
        if any((mono / item).exists() for item in ("1.0", "2.0", "4.0", "6.0")) or mono.is_dir():
            components.append("Mono: detected")
        else:
            components.append("Mono: not detected")
        if gecko.is_dir():
            components.append("Gecko: detected")
        else:
            components.append("Gecko: not detected")
        checks.append(HealthCheck(
            "components", "Gecko / Mono", INFO,
            "; ".join(components) + " (system packages may provide either)",
        ))

    # Prefix settings and wine environment.
    overrides = config["dll_overrides"]
    checks.append(HealthCheck(
        "overrides", "DLL overrides", INFO,
        overrides if overrides else "None configured",
    ))
    if config["env"]:
        env_text = ", ".join(f"{key}={value}" for key, value in config["env"].items())
    else:
        env_text = "None configured"
    checks.append(HealthCheck("env", "Prefix environment", INFO, env_text))

    # Drive mappings visible as dosdevices symlinks.
    letters = _drive_letters(root)
    checks.append(HealthCheck(
        "drives", "Mapped drives", INFO,
        ", ".join(f"{letter}:" for letter in letters) if letters else "No dosdevices mappings found",
    ))

    # Shortcuts that point at this prefix.
    valid, broken = _shortcut_report(str(prefix.get("id", "")), desktop_dir)
    if broken:
        checks.append(HealthCheck(
            "shortcuts", "Desktop shortcuts", WARNING,
            f"{len(valid)} valid, {len(broken)} broken: {', '.join(broken)}",
        ))
    else:
        checks.append(HealthCheck(
            "shortcuts", "Desktop shortcuts", OK,
            f"{len(valid)} valid shortcut(s); none broken",
        ))

    summary = {status: 0 for status in STATUSES}
    for check in checks:
        summary[check.status] += 1
    overall = ERROR if summary[ERROR] else WARNING if summary[WARNING] else OK
    return {
        "prefix_id": prefix.get("id", ""),
        "prefix_name": prefix.get("name", ""),
        "path": str(prefix.get("path") or ""),
        "status": overall,
        "summary": summary,
        "checks": [check.to_dict() for check in checks],
    }


def describe_health(report: dict[str, Any]) -> str:
    """Render a health report as plain text for the CLI."""
    summary = report.get("summary", {})
    lines = [
        f"Prefix: {report.get('prefix_name', '-')} ({report.get('path', '-')})",
        f"Status: {report.get('status', '-')} "
        f"({summary.get(ERROR, 0)} error(s), {summary.get(WARNING, 0)} warning(s), "
        f"{summary.get(INFO, 0)} info, {summary.get(OK, 0)} ok)",
        "",
    ]
    for check in report.get("checks", []):
        lines.append(
            f"[{check['status'].upper()}] {check['label']}: {check['detail']}"
        )
    return "\n".join(lines)
