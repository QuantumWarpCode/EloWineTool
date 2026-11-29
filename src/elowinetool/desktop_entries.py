"""Plan desktop entries without duplicating launcher-provided shortcuts."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .config_bridge import backup_file
from .games import is_game_installed
from .utils import atomic_write_text, expand


@dataclass(frozen=True)
class DesktopFile:
    path: Path
    name: str
    exec_line: str
    try_exec: str
    wm_class: str


@dataclass
class DesktopEntryItem:
    game_id: str
    game_name: str
    source: str
    action: str
    reason: str
    target: Path
    existing_entry: Path | None = None
    launcher: tuple[str, ...] = ("ewt",)
    backup: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "game_id": self.game_id,
            "game_name": self.game_name,
            "source": self.source,
            "action": self.action,
            "reason": self.reason,
            "target": str(self.target),
            "existing_entry": str(self.existing_entry) if self.existing_entry else None,
            "launcher": " ".join(self.launcher),
            "backup": str(self.backup) if self.backup else None,
        }


SOURCE_LABELS = {
    "steam": "Steam",
    "steam-owned": "Steam",
    "lutris": "Lutris",
    "heroic": "Heroic",
    "itch": "itch.io",
    "bottles": "Bottles",
    "minecraft": "Minecraft launcher",
    "apk": "Waydroid",
    "waydroid": "Waydroid",
}
SOURCE_TOKENS = {
    "heroic": ("heroic", "legendary", "gog", "nile"),
    "itch": ("itch",),
    "bottles": ("bottles",),
    "minecraft": ("minecraft", "prismlauncher", "polymc", "multimc", "mcpelauncher"),
}
WRITE_ACTIONS = {"create", "update"}


def desktop_directories(
    primary: Path,
    environ: Mapping[str, str] | None = None,
) -> list[Path]:
    """Return XDG application directories that may contain installed shortcuts."""
    env = dict(os.environ if environ is None else environ)
    roots: list[Path] = [primary]
    data_home = env.get("XDG_DATA_HOME")
    roots.append(expand(data_home) if data_home else Path.home() / ".local" / "share")
    data_dirs = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    roots.extend(expand(part) for part in data_dirs.split(os.pathsep) if part)

    directories: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        root = expand(root)
        directory = root if root.name == "applications" else root / "applications"
        key = str(directory.resolve())
        if key not in seen:
            seen.add(key)
            directories.append(directory)
    return directories


def load_desktop_files(directories: Iterable[Path]) -> list[DesktopFile]:
    """Read top-level ``*.desktop`` files well enough to identify their source."""
    files: list[DesktopFile] = []
    seen: set[str] = set()
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.desktop")):
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            parsed = _parse_desktop_file(path)
            if parsed:
                files.append(parsed)
    return files


def launcher_command(desktop_files: Sequence[DesktopFile] = ()) -> tuple[str, ...]:
    """Return an absolute command prefix that works from a desktop session.

    Desktop launchers do not inherit the shell's PATH, so ``Exec=ewt ...`` can
    fail even when ``ewt`` works in a terminal. The installed EloWineTool entry
    already carries the absolute pipx path; fall back to PATH and the current
    executable when that entry is unavailable.
    """
    for desktop in desktop_files:
        if desktop.path.name != "elowinetool.desktop":
            continue
        for value in (desktop.exec_line, desktop.try_exec):
            if not value:
                continue
            try:
                tokens = [
                    token for token in shlex.split(value, comments=False, posix=True)
                    if not token.startswith("%")
                ]
            except ValueError:
                continue
            if not tokens or not Path(tokens[0]).is_absolute():
                continue
            if len(tokens) >= 3 and tokens[1] == "-m" and tokens[2] == "elowinetool":
                return (tokens[0], "-m", "elowinetool")
            if Path(tokens[0]).name in {"ewt", "elo-wine-tool", "ewt-gui"}:
                return (tokens[0],)
    found = shutil.which("ewt")
    if found:
        return (str(Path(found).resolve()),)
    argv0 = str(sys.argv[0] or "")
    if argv0 and Path(argv0).is_absolute():
        return (str(Path(argv0).resolve()),)
    return (str(Path(sys.executable).resolve()), "-m", "elowinetool")


def build_plan(
    games: Iterable[dict[str, Any]],
    paths: Any,
    desktop_files: Sequence[DesktopFile] | None = None,
    launcher: Sequence[str] | None = None,
) -> list[DesktopEntryItem]:
    """Decide which games need a new or refreshed EloWineTool desktop entry.

    Existing source-launcher entries are always skipped. EloWineTool entries
    that still use a bare ``ewt`` command are backed up and refreshed so their
    icons work without a shell PATH. Nothing is touched here.
    """
    files = list(desktop_files) if desktop_files is not None else load_desktop_files(
        desktop_directories(paths.desktop_dir)
    )
    prefix = tuple(launcher) if launcher is not None else launcher_command(files)
    plan: list[DesktopEntryItem] = []
    for game in sorted(games, key=lambda item: str(item.get("name") or item.get("id") or "")):
        game_id = str(game.get("id") or "")
        name = str(game.get("name") or game_id)
        source = str(game.get("source") or "manual")
        target = paths.desktop_dir / f"ewt-{game_id}.desktop"

        if not is_game_installed(game):
            plan.append(DesktopEntryItem(
                game_id, name, source, "skip-installed",
                "game is not installed locally", target, launcher=prefix,
            ))
            continue

        own = _own_entry(game_id, files)
        if own or target.exists():
            if (
                own
                and own.path.resolve() == target.resolve()
                and not _entry_matches_launcher(own, prefix, game_id)
            ):
                plan.append(DesktopEntryItem(
                    game_id, name, source, "update",
                    "EloWineTool entry uses a launcher command that is not available from the desktop",
                    target, own.path, prefix,
                ))
            else:
                plan.append(DesktopEntryItem(
                    game_id, name, source, "skip-ewt",
                    "EloWineTool desktop entry already exists",
                    target, own.path if own else target, prefix,
                ))
            continue

        source_entry = _source_entry(game, files)
        if source_entry:
            existing, reason = source_entry
            plan.append(DesktopEntryItem(
                game_id, name, source, "skip-source", reason, target, existing.path, prefix,
            ))
            continue

        plan.append(DesktopEntryItem(
            game_id, name, source, "create",
            f"no existing entry found for {source}", target, launcher=prefix,
        ))
    return plan


def describe_plan(plan: Sequence[DesktopEntryItem], dry_run: bool = False) -> str:
    """Render a reviewable preview for CLI and GUI confirmation."""
    heading = "Desktop entry plan (dry run; no files will be written)" if dry_run else "Desktop entry plan"
    lines = [
        heading,
        "Source-launcher entries are never overwritten. Stale EloWineTool entries are backed up first.",
    ]
    for item in plan:
        if item.action == "create":
            verb = "CREATE"
        elif item.action == "update":
            verb = "UPDATE"
        else:
            verb = "SKIP"
        lines.append(
            f"{verb} {item.game_name} [{item.game_id}] ({item.source}): {item.reason}"
        )
        if item.action in WRITE_ACTIONS:
            lines.append(f"  write: {item.target}")
            if item.action == "update":
                lines.append(f"  backup: {_backup_name(item.target)}")
        elif item.existing_entry:
            lines.append(f"  existing: {item.existing_entry}")
    writes = sum(item.action in WRITE_ACTIONS for item in plan)
    lines.append(f"Summary: {writes} to write, {len(plan) - writes} skipped.")
    return "\n".join(lines)


def apply_plan(plan: Sequence[DesktopEntryItem]) -> list[Path]:
    """Write only reviewed entries; back up existing files before replacing them."""
    written: list[Path] = []
    for item in plan:
        if item.action not in WRITE_ACTIONS:
            continue
        if item.action == "create":
            if item.target.exists():
                item.action = "skip-file"
                item.reason = "target file appeared before the write"
                item.existing_entry = item.target
                continue
        elif not item.target.exists():
            item.action = "create"
            item.reason = "target file disappeared before the refresh"
            item.backup = None
        else:
            item.backup = backup_file(item.target)
        atomic_write_text(
            item.target,
            render_entry(item.game_id, item.game_name, item.launcher),
        )
        item.target.chmod(0o644)
        written.append(item.target)
    return written


def render_entry(
    game_id: str,
    name: str,
    launcher: Sequence[str] = ("ewt",),
) -> str:
    """Build a minimal freedesktop.org entry for a library game."""
    clean_name = str(name).replace("\n", " ").replace("\r", " ")
    clean_name = _escape(clean_name)
    command = shlex.join([*launcher, "games", "launch", str(game_id)])
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        f"Name={clean_name}",
        f"Exec={_escape(command)}",
    ]
    if launcher and Path(launcher[0]).is_absolute():
        lines.append(f"TryExec={_escape(launcher[0])}")
    lines.extend([
        "Comment=Launched by EloWineTool",
        "Categories=Game;",
        "Terminal=false",
        "",
    ])
    return "\n".join(lines)


def write_entry(
    game: dict[str, Any],
    directory: Path,
    launcher: Sequence[str] = ("ewt",),
) -> Path:
    """Low-level writer used by the single-game compatibility helper."""
    game_id = str(game["id"])
    target = directory / f"ewt-{game_id}.desktop"
    atomic_write_text(target, render_entry(game_id, str(game["name"]), launcher))
    target.chmod(0o644)
    return target


def _parse_desktop_file(path: Path) -> DesktopFile | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    values: dict[str, str] = {}
    in_entry = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            if in_entry:
                break
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().lower()] = value.strip()
    if not in_entry:
        return None
    return DesktopFile(
        path=path,
        name=_unescape(values.get("name", "")),
        exec_line=values.get("exec", ""),
        try_exec=values.get("tryexec", ""),
        wm_class=values.get("startupwmclass", ""),
    )


def _own_entry(game_id: str, files: Sequence[DesktopFile]) -> DesktopFile | None:
    tail = shlex.join(["games", "launch", game_id])
    for desktop in files:
        if desktop.path.name == f"ewt-{game_id}.desktop":
            return desktop
        if tail in desktop.exec_line:
            return desktop
    return None


def _entry_matches_launcher(
    desktop: DesktopFile,
    launcher: Sequence[str],
    game_id: str,
) -> bool:
    expected = shlex.join([*launcher, "games", "launch", game_id])
    return desktop.exec_line.strip() == expected


def _source_entry(
    game: dict[str, Any],
    files: Sequence[DesktopFile],
) -> tuple[DesktopFile, str] | None:
    source = str(game.get("source") or "manual").lower()
    label = SOURCE_LABELS.get(source, source)
    appid = str(game.get("steam_appid") or "").strip()
    command = _launch_command(game)
    name_key = _normalize(game.get("name"))

    for desktop in files:
        haystack = " ".join((
            desktop.path.name, desktop.exec_line, desktop.try_exec, desktop.wm_class,
        )).lower()

        if appid and _steam_evidence(haystack, appid):
            return desktop, f"{label} already has an entry for app ID {appid}"
        if source == "steam" and "steam" in haystack and _same_name(name_key, desktop.name):
            return desktop, f"{label} already has a matching entry"

        lutris_id = _lutris_id(command)
        if lutris_id and _uri_id_match(desktop.exec_line, "rungameid", lutris_id):
            return desktop, f"Lutris already has an entry for game ID {lutris_id}"
        lutris_slug = _lutris_slug(command)
        if lutris_slug and _uri_slug_match(desktop.exec_line, "rungame", lutris_slug):
            return desktop, f"Lutris already has an entry for {lutris_slug}"
        if source == "lutris" and "lutris" in haystack and _same_name(name_key, desktop.name):
            return desktop, "Lutris already has a matching entry"

        package = str(game.get("waydroid_package") or "").strip()
        if package and package.lower() in haystack and "waydroid" in haystack:
            return desktop, f"Waydroid already has an entry for {package}"

        tokens = SOURCE_TOKENS.get(source, ())
        if tokens and any(token in haystack for token in tokens) and _same_name(name_key, desktop.name):
            return desktop, f"{label} already has a matching entry"
    return None


def _launch_command(game: dict[str, Any]) -> str:
    command = game.get("launch_command")
    if isinstance(command, (list, tuple)):
        return " ".join(str(part) for part in command)
    return str(command or "")


def _steam_evidence(haystack: str, appid: str) -> bool:
    if "steam" not in haystack:
        return False
    if _uri_id_match(haystack, "rungameid", appid):
        return True
    return re.search(rf"(?<!\d){re.escape(appid)}(?!\d)", haystack) is not None


def _uri_id_match(text: str, scheme: str, value: str) -> bool:
    pattern = rf"{re.escape(scheme)}/{re.escape(value)}(?!\d)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _uri_slug_match(text: str, scheme: str, value: str) -> bool:
    pattern = rf"{re.escape(scheme)}/{re.escape(value)}(?![\w-])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _lutris_id(command: str) -> str | None:
    match = re.search(r"rungameid/(\d+)", command)
    return match.group(1) if match else None


def _lutris_slug(command: str) -> str | None:
    match = re.search(r"rungame/([^\s\"']+)", command)
    return match.group(1) if match else None


def _backup_name(path: Path) -> Path:
    """Show the backup naming pattern without predicting the apply-time stamp."""
    return path.with_name(f"{path.name}.ewt-<timestamp>.bak")


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    return "".join(char for char in text if char.isalnum())


def _same_name(expected: str, actual: str) -> bool:
    return bool(expected) and expected == _normalize(actual)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace("=", "\\=")


def _unescape(value: str) -> str:
    return value.replace("\\;", ";").replace("\\=", "=").replace("\\\\", "\\")
