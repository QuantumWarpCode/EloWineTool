"""Read-only metadata inspection for local installer scripts.

This module never executes scripts, fetches URLs, extracts archives, writes
files, or creates prefixes. It parses explicitly supplied local files so their
metadata can be reviewed or saved as inert library notes. Lutris YAML is read
with ``yaml.safe_load``; PlayOnLinux ``.pol`` files are parsed lexically as
text, never sourced or evaluated.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from .games import make_game
from .utils import EWTError

MAX_SCRIPT_BYTES = 1_000_000
_MAX_ITEMS = 100

_KNOWN_POL_VARS = ("TITLE", "PREFIX", "WINEVERSION", "EDITOR", "GAME_URL", "AUTHOR")
_POL_ASSIGN = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$")
_POL_HEADER = re.compile(r"^\s*#\s*([A-Za-z][A-Za-z ]{1,40}):\s*(.+?)\s*$")
_POL_SETID = re.compile(r"\bPOL_SetupWindow_SetID\s+(\d+)\b")
_POL_PRESENTATION = re.compile(r"\bPOL_SetupWindow_presentation\b(.*)$")
_POL_DYNAMIC = (
    ("command substitution", re.compile(r"\$\(|`")),
    ("eval", re.compile(r"\beval\b", re.IGNORECASE)),
    ("source/include", re.compile(r"\bsource\b|\.\s+[\"'/]", re.IGNORECASE)),
    ("privilege escalation", re.compile(r"\bsudo\b", re.IGNORECASE)),
    ("download command", re.compile(r"\bPOL_Download\b|\bwget\b|\bcurl\b", re.IGNORECASE)),
    ("wine execution", re.compile(r"\bPOL_Wine\b|\bPOL_Call\b|\bPOL_Install_", re.IGNORECASE)),
    ("root command", re.compile(r"\bPOL_Function_RootCommand\b", re.IGNORECASE)),
)


@dataclass(frozen=True)
class LutrisInstallScriptView:
    """Metadata extracted from a local Lutris installer YAML."""

    source_kind: str
    source_file: str
    name: str
    game_slug: str
    version: str
    slug: str
    runner: str
    wrapped: bool
    game_fields: tuple[str, ...]
    file_summary: tuple[dict[str, str], ...]
    installer_step_counts: dict[str, int]
    requirements: dict[str, str]
    warnings: tuple[str, ...]
    read_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["game_fields"] = list(self.game_fields)
        data["file_summary"] = list(self.file_summary)
        data["warnings"] = list(self.warnings)
        return data


@dataclass(frozen=True)
class PolScriptView:
    """Metadata extracted lexically from a local PlayOnLinux script."""

    source_kind: str
    source_file: str
    title: str
    prefix: str
    wine_version: str
    publisher: str
    publisher_site: str
    author: str
    script_id: str
    setup_images: tuple[str, ...]
    header: dict[str, str]
    risk_flags: tuple[str, ...]
    warnings: tuple[str, ...]
    read_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["setup_images"] = list(self.setup_images)
        data["risk_flags"] = list(self.risk_flags)
        data["warnings"] = list(self.warnings)
        return data


def _limited_text(path: Path, max_bytes: int) -> tuple[str, tuple[str, ...]]:
    warnings: list[str] = []
    if path.is_symlink():
        warnings.append("Script path is a symlink; verify its target before trusting it.")
    with path.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise EWTError(
            f"Installer script {path.name} exceeds {max_bytes} bytes "
            "and was not parsed"
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
        warnings.append("Non-UTF-8 bytes were replaced; verify the script manually.")
    return text, tuple(warnings)


def _short(value: Any, limit: int = 300) -> str:
    text = str(value or "").strip().replace("\x00", "")
    return text[:limit]


def _first(mapping: dict[str, Any], key: str) -> str:
    return _short(mapping.get(key))


def _lutris_file_entry(item: Any) -> dict[str, str]:
    if isinstance(item, str):
        text = _short(item)
        if text.startswith("N/A:"):
            return {"kind": "user-provided", "detail": _short(text[4:])}
        if text.startswith("$STEAM:"):
            return {"kind": "steam", "detail": text}
        if text.startswith("$"):
            return {"kind": "local-reference", "detail": text}
        return {"kind": "url", "detail": text}
    if isinstance(item, dict):
        detail = _short(
            item.get("url") or item.get("filename") or item.get("path") or ""
        )
        if not detail:
            detail = next(
                (_short(value) for value in item.values() if isinstance(value, str)),
                "",
            )
        if detail.startswith("N/A:"):
            kind = "user-provided"
        elif detail.startswith("$"):
            kind = "local-reference"
        elif detail.startswith(("http://", "https://")):
            kind = "url"
        else:
            kind = "unspecified"
        return {"kind": kind, "detail": detail}
    return {"kind": "unknown", "detail": ""}


def _lutris_empty(source_file: str, warning: str) -> LutrisInstallScriptView:
    return LutrisInstallScriptView(
        source_kind="lutris-installer",
        source_file=source_file,
        name="", game_slug="", version="", slug="", runner="", wrapped=False,
        game_fields=(), file_summary=(), installer_step_counts={}, requirements={},
        warnings=(warning,),
    )


def parse_lutris_installer_text(
    text: str,
    *,
    source_file: str = "",
    max_bytes: int = MAX_SCRIPT_BYTES,
) -> LutrisInstallScriptView:
    """Parse a Lutris installer YAML string without running any instruction."""
    if len(text.encode("utf-8")) > max_bytes:
        raise EWTError(f"Installer script exceeds {max_bytes} bytes and was not parsed")
    try:
        import yaml  # system PyYAML; used only through safe_load
    except ImportError:
        return _lutris_empty(source_file, "PyYAML is unavailable; installer was not parsed.")

    try:
        data = yaml.safe_load(text)
    except Exception as exc:  # yaml.YAMLError and unsafe tags must never execute
        return _lutris_empty(source_file, f"Malformed installer YAML: {_short(exc, 160)}")
    if not isinstance(data, dict):
        return _lutris_empty(source_file, "Installer root is not a mapping.")

    warnings: list[str] = []
    script = data.get("script")
    wrapped = isinstance(script, dict)
    meta = script if wrapped else data
    if not isinstance(meta, dict):
        meta = data

    game = meta.get("game")
    game = game if isinstance(game, dict) else {}
    files = meta.get("files") if isinstance(meta.get("files"), list) else []
    installer = meta.get("installer") if isinstance(meta.get("installer"), list) else []
    if not game and not installer:
        warnings.append("No game or installer section was found.")

    step_counts: dict[str, int] = {}
    for step in installer[:_MAX_ITEMS]:
        if isinstance(step, dict):
            for name in step:
                key = _short(name, 60)
                step_counts[key] = step_counts.get(key, 0) + 1
        else:
            step_counts["unparsed"] = step_counts.get("unparsed", 0) + 1

    return LutrisInstallScriptView(
        source_kind="lutris-installer",
        source_file=source_file,
        name=_first(meta, "name") or _first(data, "name"),
        game_slug=_first(meta, "game_slug") or _first(data, "game_slug"),
        version=_first(meta, "version") or _first(data, "version"),
        slug=_first(meta, "slug") or _first(data, "slug"),
        runner=_first(meta, "runner") or _first(data, "runner"),
        wrapped=wrapped,
        game_fields=tuple(
            key for key in ("exe", "prefix", "working_dir", "args") if key in game
        ),
        file_summary=tuple(
            _lutris_file_entry(item) for item in files[:_MAX_ITEMS]
        ),
        installer_step_counts=step_counts,
        requirements={
            key: _short(meta.get(key))
            for key in ("require-binaries", "requires", "extends", "install_complete_text")
            if meta.get(key)
        },
        warnings=tuple(warnings),
    )


def _pol_value(text: str, variables: dict[str, str]) -> str:
    try:
        parts = shlex.split(text, comments=True, posix=True)
    except ValueError:
        parts = text.split()
    if not parts:
        return ""
    raw = parts[0]
    if raw.startswith("$"):
        return variables.get(raw[1:], raw)
    return raw


def _pol_empty(source_file: str, warning: str) -> PolScriptView:
    return PolScriptView(
        source_kind="playonlinux-script",
        source_file=source_file,
        title="", prefix="", wine_version="", publisher="", publisher_site="",
        author="", script_id="", setup_images=(), header={}, risk_flags=(),
        warnings=(warning,),
    )


def parse_pol_script_text(
    text: str,
    *,
    source_file: str = "",
    max_bytes: int = MAX_SCRIPT_BYTES,
) -> PolScriptView:
    """Read PlayOnLinux metadata from shell text without sourcing it."""
    if len(text.encode("utf-8")) > max_bytes:
        raise EWTError(f"Installer script exceeds {max_bytes} bytes and was not parsed")

    variables: dict[str, str] = {}
    header: dict[str, str] = {}
    presentation: list[str] = []
    script_id = ""
    setup_images: list[str] = []
    risk_flags: list[str] = []
    warnings: list[str] = []

    for line in text.splitlines()[:5000]:
        match = _POL_ASSIGN.match(line)
        if match and match.group(1) in _KNOWN_POL_VARS:
            variables[match.group(1)] = _pol_value(match.group(2), variables)
            continue
        header_match = _POL_HEADER.match(line)
        if header_match:
            key = _short(header_match.group(1), 40)
            if key not in header:
                header[key] = _short(header_match.group(2))
            continue
        id_match = _POL_SETID.search(line)
        if id_match and not script_id:
            script_id = id_match.group(1)
            continue
        presentation_match = _POL_PRESENTATION.search(line)
        if presentation_match and not presentation:
            try:
                presentation = shlex.split(presentation_match.group(1), comments=True)
            except ValueError:
                presentation = presentation_match.group(1).split()
            continue
        image_match = re.search(r"\bPOL_GetSetupImages\b(.*)$", line)
        if image_match:
            try:
                images = shlex.split(image_match.group(1), comments=True)
            except ValueError:
                images = image_match.group(1).split()
            for image in images[:4]:
                if str(image).startswith(("http://", "https://")):
                    setup_images.append(str(image))
        for label, pattern in _POL_DYNAMIC:
            if label not in risk_flags and pattern.search(line):
                risk_flags.append(label)

    if not variables and not presentation and not header:
        warnings.append("No standard PlayOnLinux metadata was found.")

    presentation = [_pol_value(item, variables) for item in presentation[:5]]
    padded = presentation + [""] * (5 - len(presentation))
    return PolScriptView(
        source_kind="playonlinux-script",
        source_file=source_file,
        title=variables.get("TITLE") or padded[0],
        prefix=variables.get("PREFIX") or padded[4],
        wine_version=variables.get("WINEVERSION", ""),
        publisher=variables.get("EDITOR") or padded[1],
        publisher_site=variables.get("GAME_URL") or padded[2],
        author=variables.get("AUTHOR") or padded[3],
        script_id=script_id,
        setup_images=tuple(setup_images[:8]),
        header=header,
        risk_flags=tuple(risk_flags),
        warnings=tuple(warnings),
    )


def inspect_lutris_installer(
    path: Path, *, max_bytes: int = MAX_SCRIPT_BYTES,
) -> LutrisInstallScriptView:
    """Parse a local Lutris installer file without modifying it."""
    text, warnings = _limited_text(path, max_bytes)
    view = parse_lutris_installer_text(text, source_file=str(path), max_bytes=max_bytes)
    if warnings:
        return LutrisInstallScriptView(**dict(asdict(view), warnings=warnings))
    return view


def inspect_pol_script(
    path: Path, *, max_bytes: int = MAX_SCRIPT_BYTES,
) -> PolScriptView:
    """Parse a local PlayOnLinux script file without modifying it."""
    text, warnings = _limited_text(path, max_bytes)
    view = parse_pol_script_text(text, source_file=str(path), max_bytes=max_bytes)
    if warnings:
        return PolScriptView(**dict(asdict(view), warnings=warnings))
    return view


def inspect_script(
    path: Path, kind: str = "auto", *, max_bytes: int = MAX_SCRIPT_BYTES,
) -> LutrisInstallScriptView | PolScriptView:
    """Inspect one explicit local script path by extension or forced kind."""
    resolved = Path(path).expanduser()
    if not resolved.is_file():
        raise EWTError(f"Installer script not found: {resolved}")
    suffix = resolved.suffix.lower()
    if kind == "auto":
        if suffix in {".yml", ".yaml"}:
            kind = "lutris"
        elif suffix == ".pol" or resolved.name.endswith(".pol.sh"):
            kind = "pol"
        else:
            raise EWTError(
                f"Cannot identify installer type for {resolved.name}; use --kind"
            )
    if kind == "lutris":
        return inspect_lutris_installer(resolved, max_bytes=max_bytes)
    if kind == "pol":
        return inspect_pol_script(resolved, max_bytes=max_bytes)
    raise EWTError("kind must be auto, lutris, or pol")


def _view_name(view: Any, path: Path) -> str:
    return (
        getattr(view, "name", "") or getattr(view, "title", "") or path.stem
    )


def _view_notes(view: Any) -> str:
    data = view.to_dict()
    keep = (
        "source_kind", "source_file", "name", "title", "game_slug", "version",
        "slug", "runner", "prefix", "wine_version", "publisher", "author",
        "script_id", "game_fields", "file_summary", "installer_step_counts",
        "requirements", "risk_flags", "warnings",
    )
    lines = [f"{key}: {data[key]}" for key in keep if key in data and data[key]]
    lines.append(
        "Metadata-only installer record. EloWineTool will not run, download, "
        "install, or repair anything from it."
    )
    return "\n".join(lines)


def game_record_from_view(view: Any) -> dict[str, Any]:
    """Build an inert game record from inspected installer metadata."""
    source = str(getattr(view, "source_kind", "installer-metadata"))
    game = make_game(
        _view_name(view, Path(getattr(view, "source_file", ""))),
        source=source,
        notes=_view_notes(view),
        metadata_only=True,
    )
    game["installer"] = view.to_dict()
    return game


def summarize_install_scripts(views: Iterable[Any]) -> dict[str, Any]:
    """Return compact, non-executable statistics for a set of views."""
    items = list(views)
    kinds: dict[str, int] = {}
    warnings = 0
    for view in items:
        kind = str(getattr(view, "source_kind", "unknown"))
        kinds[kind] = kinds.get(kind, 0) + 1
        warnings += len(getattr(view, "warnings", ()))
    return {
        "count": len(items),
        "kinds": kinds,
        "warnings": warnings,
        "read_only": True,
    }
