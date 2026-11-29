"""Read and safely update Steam's per-app Proton compatibility mapping.

This is the mechanism Steam uses when a native Linux build must be replaced by
a Proton version. Paths are always discovered locally; no path is ever stored
in a portable known config.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from .config_bridge import FileChange, apply_changes, preview_changes
from .utils import (
    EWTError,
    _vdf_brace_delta,
    _vdf_escape,
    find_steam_roots,
    parse_vdf,
    steam_is_running,
    steam_libraries,
)

FORCED_PRIORITY = "250"
Confirm = Callable[[str], bool]
Log = Callable[[str], None]


@dataclass(frozen=True)
class SteamCompatEntry:
    appid: str
    name: str
    path: Path
    compat_tool: str
    config: str
    priority: str
    installed: bool = True

    @property
    def key(self) -> str:
        return self.appid


def _find_mapping(data: Any) -> dict[str, Any]:
    """Find CompatToolMapping anywhere in a Steam config VDF."""
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).casefold() == "compattoolmapping" and isinstance(value, dict):
                return value
            found = _find_mapping(value)
            if found:
                return found
    elif isinstance(data, list):
        for value in data:
            found = _find_mapping(value)
            if found:
                return found
    return {}


def _field(data: Any, key: str) -> Any:
    """Read a VDF field case-insensitively."""
    if not isinstance(data, dict):
        return None
    for name, value in data.items():
        if str(name).casefold() == key.casefold():
            return value
    return None


def _app_names(roots: Sequence[Path]) -> dict[str, str]:
    names: dict[str, str] = {}
    for library in steam_libraries(list(roots)):
        for manifest in sorted((library / "steamapps").glob("appmanifest_*.acf")):
            try:
                data = parse_vdf(manifest)
            except (OSError, ValueError):
                continue
            app_state = data.get("AppState") if isinstance(data, dict) else {}
            if not isinstance(app_state, dict):
                continue
            appid = str(_field(app_state, "appid") or "")
            name = str(_field(app_state, "name") or "")
            if appid and name:
                names.setdefault(appid, name)
    return names


def list_entries(
    roots: Sequence[Path] | None = None, installed_only: bool = True
) -> list[SteamCompatEntry]:
    """Discover locally installed Steam apps and their compatibility mapping."""
    steam_roots = list(roots) if roots is not None else find_steam_roots()
    names = _app_names(steam_roots)
    entries: list[SteamCompatEntry] = []
    seen: set[tuple[str, Path]] = set()

    for root in steam_roots:
        config = root / "config" / "config.vdf"
        if not config.is_file():
            continue
        try:
            mapping = _find_mapping(parse_vdf(config))
        except (OSError, ValueError):
            continue
        mapping = {
            str(appid): value for appid, value in mapping.items()
            if str(appid) != "0" and isinstance(value, dict)
        }
        appids = sorted(names if installed_only else set(names) | set(mapping))
        for appid in appids:
            key = (appid, config.resolve())
            if key in seen:
                continue
            seen.add(key)
            current = mapping.get(appid, {})
            entries.append(SteamCompatEntry(
                appid=appid,
                name=names.get(appid, f"Steam app {appid}"),
                path=config,
                compat_tool=str(_field(current, "name") or ""),
                config=str(_field(current, "config") or ""),
                priority=str(_field(current, "priority") or ""),
                installed=appid in names,
            ))
    return entries


def describe(entry: SteamCompatEntry) -> dict[str, Any]:
    """Flatten a Steam compatibility entry for read-only inspection."""
    return {
        "id": entry.key,
        "name": entry.name,
        "runner": "steam",
        "installed": entry.installed,
        "config_file": str(entry.path),
        "appid": entry.appid,
        "compat_tool": entry.compat_tool,
        "config": entry.config,
        "priority": entry.priority,
    }


def _section_bounds(lines: list[str], key: str) -> tuple[int, int]:
    """Return the exclusive inner bounds of a named VDF section."""
    pattern = re.compile(
        r'^\s*"' + re.escape(key) + r'"[ \t]*(\{)?[ \t]*\r?\n?$', re.IGNORECASE
    )
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if not match:
            continue
        brace = index if match.group(1) else index + 1
        if brace >= len(lines) or "{" not in lines[brace]:
            while brace < len(lines) and not lines[brace].strip():
                brace += 1
        if brace >= len(lines) or "{" not in lines[brace]:
            continue
        depth = 0
        for position in range(brace, len(lines)):
            depth += _vdf_brace_delta(lines[position])
            if depth <= 0:
                if position <= brace:
                    break
                return brace + 1, position
        break
    raise EWTError(f"Steam config has no usable {key} section")


def _app_bounds(
    lines: list[str], start: int, end: int, appid: str
) -> tuple[int, int] | None:
    """Return the inner bounds of one app block, or None when it is absent."""
    pattern = re.compile(
        r'^\s*"' + re.escape(appid) + r'"[ \t]*(\{)?[ \t]*\r?\n?$'
    )
    found: list[tuple[int, int]] = []
    for index in range(start, end):
        match = pattern.match(lines[index])
        if not match:
            continue
        brace = index if match.group(1) else index + 1
        if brace >= end or "{" not in lines[brace]:
            while brace < end and not lines[brace].strip():
                brace += 1
        if brace >= end or "{" not in lines[brace]:
            continue
        depth = 0
        for position in range(brace, end):
            depth += _vdf_brace_delta(lines[position])
            if depth <= 0:
                if position <= brace:
                    raise EWTError(
                        f"Single-line Steam compatibility mapping for app {appid} is not supported"
                    )
                found.append((brace + 1, position))
                break
    if len(found) > 1:
        raise EWTError(f"Duplicate Steam compatibility mapping for app {appid}")
    return found[0] if found else None


def _indent_within(lines: list[str], start: int, end: int, fallback: str) -> str:
    """Find the indentation used by real content within a VDF section."""
    for line in lines[start:end]:
        stripped = line.strip()
        if stripped and stripped not in ("{", "}"):
            match = re.match(r"^(\s*)", line)
            if match:
                return match.group(1)
    return fallback


def _closing_brace(text: str, opening: int) -> int:
    """Find the brace matching ``opening`` while ignoring quoted braces."""
    depth = 0
    quoted = False
    escaped = False
    for index in range(opening, len(text)):
        char = text[index]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    raise EWTError("Steam config has an unbalanced VDF section")


def _key_span(
    text: str, key: str, start: int = 0, end: int | None = None
) -> tuple[int, int] | None:
    """Locate a named VDF section and return its brace positions."""
    end = len(text) if end is None else end
    pattern = re.compile(r'"' + re.escape(key) + r'"\s*\{', re.IGNORECASE)
    for match in pattern.finditer(text, start, end):
        opening = match.end() - 1
        closing = _closing_brace(text, opening)
        if closing <= end:
            return opening, closing
    return None


def _inline_fields(body: str, tool: str) -> str:
    """Rewrite the fields in a single-line mapping block without duplicating keys."""
    field_pattern = re.compile(
        r'"((?:\\.|[^"\\])*)"\s+"((?:\\.|[^"\\])*)"'
    )
    order: list[str] = []
    values: dict[str, tuple[str, str]] = {}
    for match in field_pattern.finditer(body):
        key = match.group(1).casefold()
        if key not in values:
            order.append(key)
        values[key] = (match.group(1), match.group(2))
    for key, value in (
        ("name", tool),
        ("config", ""),
        ("priority", FORCED_PRIORITY),
    ):
        folded = key.casefold()
        if folded not in order:
            order.append(folded)
        values[folded] = (key, _vdf_escape(value))
    rendered = " ".join(
        f'"{values[key][0]}" "{values[key][1]}"' for key in order
    )
    leading = body[:len(body) - len(body.lstrip())]
    trailing = body[len(body.rstrip()):]
    return f"{leading}{rendered}{trailing}"


def _set_value(
    lines: list[str], start: int, end: int, key: str, value: str, newline: str
) -> None:
    pattern = re.compile(
        r'^(\s*)"' + re.escape(key) + r'"\s+"((?:\\.|[^"\\])*)"\s*\r?\n?$',
        re.IGNORECASE,
    )
    matches = [index for index in range(start, end) if pattern.match(lines[index])]
    if matches:
        suffix = "\r\n" if lines[matches[0]].endswith("\r\n") else newline
        lines[matches[0]] = (
            f'{pattern.match(lines[matches[0]]).group(1)}"{key}"\t\t'
            f'"{_vdf_escape(value)}"{suffix}'
        )
        for index in reversed(matches[1:]):
            del lines[index]
        return
    indent = _indent_within(lines, start, end, "\t")
    lines.insert(start, f'{indent}"{key}"\t\t"{_vdf_escape(value)}"{newline}')


def render_change(text: str, appid: str, tool: str) -> str:
    """Return config.vdf text with one app pinned to a compatibility tool."""
    lines = text.splitlines(keepends=True)
    if not lines:
        raise EWTError("Steam config is empty")
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"

    section_span = _key_span(text, "CompatToolMapping")
    if section_span is not None:
        section_open, section_close = section_span
        section_body = text[section_open + 1:section_close]
        app_span = _key_span(text, appid, section_open + 1, section_close)
        if app_span is not None:
            app_open, app_close = app_span
            app_body = text[app_open + 1:app_close]
            if "\n" not in app_body:
                return (
                    text[:app_open + 1]
                    + _inline_fields(app_body, tool)
                    + text[app_close:]
                )
        elif "\n" not in section_body:
            block = (
                f'"{_vdf_escape(appid)}" {{ "name" "{_vdf_escape(tool)}" '
                f'"config" "" "priority" "{FORCED_PRIORITY}" }}'
            )
            leading = section_body[:len(section_body) - len(section_body.lstrip())]
            return (
                text[:section_open + 1] + leading + block + " "
                + section_body[len(leading):] + text[section_close:]
            )

    section_start, section_end = _section_bounds(lines, "CompatToolMapping")
    bounds = _app_bounds(lines, section_start, section_end, appid)
    if bounds is None:
        indent = _indent_within(lines, section_start, section_end, "\t\t\t\t")
        block = [
            f'{indent}"{_vdf_escape(appid)}"{newline}',
            f"{indent}{{{newline}",
            f'{indent}\t"name"\t\t"{_vdf_escape(tool)}"{newline}',
            f'{indent}\t"config"\t\t""{newline}',
            f'{indent}\t"priority"\t\t"{FORCED_PRIORITY}"{newline}',
            f"{indent}}}{newline}",
        ]
        lines[section_start:section_start] = block
        return "".join(lines)

    for key, value in (("priority", FORCED_PRIORITY), ("name", tool), ("config", "")):
        section_start, section_end = _section_bounds(lines, "CompatToolMapping")
        bounds = _app_bounds(lines, section_start, section_end, appid)
        if bounds is None:  # pragma: no cover - the app block was just confirmed
            raise EWTError(f"Steam compatibility mapping for app {appid} disappeared")
        _set_value(lines, bounds[0], bounds[1], key, value, newline)
    return "".join(lines)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise EWTError(
            f"Steam config {path.name} is not valid UTF-8; refusing to rewrite it"
        ) from exc
    except OSError as exc:
        raise EWTError(f"Cannot read Steam config {path}: {exc}") from exc


def propose_changes(
    entries: Iterable[SteamCompatEntry], tool: str
) -> list[FileChange]:
    """Build one backed-up change per Steam config file, for all matched apps."""
    by_path: dict[Path, list[SteamCompatEntry]] = {}
    for entry in entries:
        by_path.setdefault(entry.path, []).append(entry)

    changes: list[FileChange] = []
    for path, group in by_path.items():
        before = _read_text(path)
        after = before
        updated: list[str] = []
        for entry in sorted(group, key=lambda item: item.appid):
            candidate = render_change(after, entry.appid, tool)
            if candidate != after:
                after = candidate
                updated.append(entry.appid)
        if updated:
            changes.append(FileChange(
                path, before, after,
                label=f"Steam apps {', '.join(updated)}",
            ))
    return changes


def propose_change(entry: SteamCompatEntry, tool: str) -> FileChange:
    """Build a previewable, backed-up change to one Steam config file."""
    changes = propose_changes([entry], tool)
    if changes:
        return changes[0]
    before = _read_text(entry.path)
    return FileChange(entry.path, before, before, label=f"Steam: {entry.name}")


def dry_run(entries: Iterable[SteamCompatEntry] | SteamCompatEntry, tool: str) -> str:
    """Render compatibility tool changes without writing anything."""
    if isinstance(entries, SteamCompatEntry):
        entries = [entries]
    return preview_changes(propose_changes(entries, tool))


def apply_tool(
    entries: Iterable[SteamCompatEntry] | SteamCompatEntry,
    tool: str,
    confirm: Confirm,
    log: Log | None = None,
) -> Any:
    """Preview, back up and write mappings after confirmation."""
    if isinstance(entries, SteamCompatEntry):
        entries = [entries]
    if steam_is_running():
        raise EWTError("Steam is running; fully exit Steam before changing compatibility tools")
    return apply_changes(propose_changes(entries, tool), confirm=confirm, log=log)
