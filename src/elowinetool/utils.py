"""Small, dependency-free helpers used across EloWineTool."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence


class EWTError(Exception):
    """User-facing error."""


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slugify(value: str, max_len: int = 64) -> str:
    value = value.strip().lower()
    value = re.sub(r"['’]", "", value)
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = value.strip("-")
    return (value or "item")[:max_len].rstrip("-")


def expand(path: str | Path) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(path)))).expanduser()


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def read_json(path: Path, default: Any = None, strict: bool = False) -> Any:
    """Read JSON, optionally treating a missing/corrupt file as an error.

    Strict mode is used for user-owned state and settings so malformed files
    are preserved as ``.corrupt`` instead of being silently replaced.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        if not strict:
            return default
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.corrupt-{stamp}")
        try:
            path.replace(backup)
        except OSError:
            backup = path
        raise EWTError(
            f"Invalid JSON in {path}" + (f"; preserved as {backup}" if backup != path else "")
        ) from exc


def write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def which_all(name: str) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        candidate = Path(directory).expanduser() / name
        try:
            resolved = str(candidate.resolve())
        except OSError:
            continue
        if candidate.is_file() and os.access(candidate, os.X_OK) and resolved not in seen:
            seen.add(resolved)
            found.append(candidate)
    return found


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def _apk_package_from_filename(source: Path) -> str | None:
    """Common APK naming convention: com.example.game_1.2.apk."""
    match = re.match(
        r"([A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*"
        r"(?:\.[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*)+)(?:[_-]v?\d|-v?\d|$)",
        source.stem,
    )
    return match.group(1) if match else None


def apk_package_id(path: str | Path) -> str | None:
    """Read an APK's package ID without needing aapt or an Android SDK.

    Binary Android manifests are handled directly; plain-text manifests and a
    filename heuristic cover unusual APKs whose manifest cannot be decoded.
    """
    source = expand(path)
    try:
        with zipfile.ZipFile(source) as archive:
            manifest = archive.read("AndroidManifest.xml")
    except (OSError, KeyError, zipfile.BadZipFile):
        return _apk_package_from_filename(source)

    if manifest.lstrip().startswith((b"<?xml", b"<manifest")):
        text = manifest.decode("utf-8", "ignore")
        match = re.search(r"\bpackage\s*=\s*[\"']([^\"']+)", text)
        return match.group(1) if match else None

    def u16(offset: int) -> int:
        return struct.unpack_from("<H", manifest, offset)[0]

    def u32(offset: int) -> int:
        return struct.unpack_from("<I", manifest, offset)[0]

    def length_at(offset: int) -> tuple[int, int]:
        first = manifest[offset]
        offset += 1
        if first & 0x80:
            return ((first & 0x7F) << 8) | manifest[offset], offset + 1
        return first, offset

    if len(manifest) < 8 or u16(0) != 0x0003:
        return None

    strings: list[str] = []
    offset = 8
    while offset + 8 <= len(manifest):
        chunk_type = u16(offset)
        chunk_header = u16(offset + 2)
        chunk_size = u32(offset + 4)
        if chunk_size < 8 or offset + chunk_size > len(manifest):
            break
        if chunk_type == 0x0001 and chunk_header >= 28 and offset + 28 <= len(manifest):
            count = u32(offset + 8)
            flags = u32(offset + 16)
            strings_start = u32(offset + 20)
            base = offset + chunk_header
            data_base = offset + strings_start
            try:
                for index in range(count):
                    item_offset = u32(base + index * 4)
                    cursor = data_base + item_offset
                    if flags & 0x100:
                        _, cursor = length_at(cursor)
                        byte_length, cursor = length_at(cursor)
                        strings.append(manifest[cursor:cursor + byte_length].decode("utf-8", "replace"))
                    else:
                        char_length = u16(cursor)
                        cursor += 2
                        strings.append(manifest[cursor:cursor + char_length * 2].decode("utf-16-le", "replace"))
            except (IndexError, struct.error, UnicodeError):
                strings = []
        elif chunk_type == 0x0102 and chunk_header >= 16 and offset + 32 <= len(manifest):
            name_index = u32(offset + 20)
            attribute_start = u16(offset + 24)
            attribute_size = u16(offset + 26)
            attribute_count = u16(offset + 28)
            if name_index < len(strings) and strings[name_index] == "manifest" and attribute_size >= 20:
                cursor = offset + attribute_start
                for _ in range(attribute_count):
                    if cursor + 20 > offset + chunk_size:
                        break
                    attr_name = u32(cursor + 4)
                    raw_value = u32(cursor + 8)
                    if (
                        attr_name < len(strings)
                        and strings[attr_name] == "package"
                        and raw_value != 0xFFFFFFFF
                        and raw_value < len(strings)
                    ):
                        return strings[raw_value]
                    cursor += attribute_size
        offset += chunk_size

    return _apk_package_from_filename(source)


def run_command(
    cmd: Sequence[str | Path],
    env: dict[str, str] | None = None,
    cwd: str | Path | None = None,
    capture: bool = True,
    check: bool = False,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    argv = [str(item) for item in cmd]
    full_env = os.environ.copy()
    if env:
        full_env.update({k: str(v) for k, v in env.items()})
    try:
        proc = subprocess.run(
            argv,
            env=full_env,
            cwd=str(cwd) if cwd else None,
            capture_output=capture,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise EWTError(f"Command timed out: {' '.join(argv)}") from exc
    except OSError as exc:
        raise EWTError(f"Could not run {' '.join(argv)}: {exc}") from exc
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise EWTError(
            f"Command failed ({proc.returncode}): {' '.join(argv)}"
            + (f"\n{detail}" if detail else "")
        )
    return proc


def first_line(text: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"


def format_table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    rows = [[("" if cell is None else str(cell)) for cell in row] for row in rows]
    if not rows:
        return "  (none)"
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], len(cell))
    line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    separator = "  ".join("-" * w for w in widths)
    body = ["  ".join(row[i].ljust(widths[i]) for i in range(len(headers))) for row in rows]
    return "\n".join([line.rstrip(), separator, *[r.rstrip() for r in body]])


_VDF_TOKEN_RE = re.compile(r'"((?:\\.|[^"\\])*)"|([{}])')


def parse_vdf(path: str | Path) -> dict[str, Any]:
    """Parse a Valve Data Format file (ACF, VDF, libraryfolders.vdf).

    Parsing is iterative so deeply nested or truncated Steam files cannot hit
    Python's recursion limit. Stray braces are ignored instead of discarding
    the rest of the document.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    tokens: list[tuple[str, str]] = []
    for match in _VDF_TOKEN_RE.finditer(text):
        if match.group(1) is not None:
            tokens.append(("str", match.group(1).replace("\\\"", '"').replace("\\\\", "\\")))
        else:
            tokens.append(("brace", match.group(2)))

    root: dict[str, Any] = {}
    stack: list[dict[str, Any]] = [root]
    pending_key: str | None = None
    for kind, value in tokens:
        if kind == "brace":
            if value == "{":
                if len(stack) >= 64:
                    raise ValueError("VDF nesting is too deep")
                child: dict[str, Any] = {}
                if pending_key is not None:
                    stack[-1][pending_key] = child
                    pending_key = None
                stack.append(child)
            else:
                if len(stack) > 1:
                    stack.pop()
                pending_key = None
        elif pending_key is None:
            pending_key = value
        else:
            stack[-1][pending_key] = value
            pending_key = None
    return root


def steam_userdata_configs(steam_roots: Sequence[Path] | None = None) -> list[Path]:
    """Return Steam localconfig.vdf files, one per user data directory."""
    configs: list[Path] = []
    for root in list(steam_roots) if steam_roots is not None else find_steam_roots():
        for config in sorted((root / "userdata").glob("*/config/localconfig.vdf")):
            resolved = config.resolve()
            if resolved not in [c.resolve() for c in configs]:
                configs.append(config)
    return configs


def steam_launch_options(steam_roots: Sequence[Path] | None = None) -> dict[str, str]:
    """Read per-app Launch Options from Steam's localconfig.vdf files."""
    options: dict[str, str] = {}
    for config in steam_userdata_configs(steam_roots):
        try:
            data = parse_vdf(config)
        except (OSError, ValueError):
            continue
        store = data.get("UserLocalConfigStore", {})
        software = store.get("Software") or store.get("software") or {}
        valve = software.get("Valve") or software.get("valve") or {}
        steam = valve.get("Steam") or valve.get("steam") or {}
        apps = steam.get("apps") or steam.get("Apps") or {}
        for appid, entry in apps.items():
            if isinstance(entry, dict) and entry.get("LaunchOptions"):
                options.setdefault(str(appid), str(entry["LaunchOptions"]))
    return options


def steam_is_running() -> bool:
    """True when the Steam client process is alive (webhelpers do not count)."""
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if (proc / "comm").read_text(encoding="utf-8").strip().lower() == "steam":
                return True
        except OSError:
            continue
    return False


def _vdf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _vdf_brace_delta(line: str) -> int:
    """Count braces outside quoted strings on one VDF line."""
    delta = 0
    for match in _VDF_TOKEN_RE.finditer(line):
        token = match.group(2)
        if token == "{":
            delta += 1
        elif token == "}":
            delta -= 1
    return delta


def _replace_vdf_app_value(text: str, appid: str, key: str, value: str) -> str | None:
    """Set a value inside an app's VDF block, preserving the rest of the file."""
    lines = text.splitlines(keepends=True)
    brace_line = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not (stripped.startswith('"') and stripped[1:].split('"', 1)[0] == appid):
            continue
        after_id = stripped[len(appid) + 2:]
        if "{" in after_id:
            brace_line = index
            break
        candidate = index + 1
        while candidate < len(lines) and not lines[candidate].strip():
            candidate += 1
        if candidate < len(lines) and lines[candidate].lstrip().startswith("{"):
            brace_line = candidate
            break
    if brace_line is None:
        return None

    depth = 0
    closing = None
    for index in range(brace_line, len(lines)):
        depth += _vdf_brace_delta(lines[index])
        if depth <= 0:
            closing = index
            break
    if closing is None or closing <= brace_line:
        # Single-line app blocks are rare; leave them untouched rather than
        # inserting a Launch Options entry outside the block.
        return None

    newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    entry = f'"{key}"\t\t"{_vdf_escape(value)}"'
    pattern = re.compile(r'^(\s*)"' + re.escape(key) + r'"\s+"((?:\\.|[^"\\])*)"\s*\r?\n?$')
    for index in range(brace_line + 1, closing):
        match = pattern.match(lines[index])
        if match:
            suffix = "\r\n" if lines[index].endswith("\r\n") else newline
            lines[index] = f"{match.group(1)}{entry}{suffix}"
            return "".join(lines)

    indent_match = re.match(r"^(\s*)", lines[brace_line + 1] if brace_line + 1 < closing else "")
    indent = indent_match.group(1) if indent_match else "\t\t"
    lines.insert(brace_line + 1, f"{indent}{entry}{newline}")
    return "".join(lines)


def set_steam_launch_options(
    appid: str, options: str, steam_roots: Sequence[Path] | None = None
) -> list[Path]:
    """Write Launch Options for an app; returns the config files updated."""
    updated: list[Path] = []
    for config in steam_userdata_configs(steam_roots):
        try:
            text = config.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        replacement = _replace_vdf_app_value(text, str(appid), "LaunchOptions", options)
        if replacement is None or replacement == text:
            continue
        mode = config.stat().st_mode
        atomic_write_text(config, replacement)
        config.chmod(mode)
        updated.append(config)
    return updated


def find_steam_roots() -> list[Path]:
    roots: list[Path] = []
    env_root = os.environ.get("STEAM_PATH")
    candidates = [
        env_root,
        "~/.steam/steam",
        "~/.local/share/Steam",
        "~/.var/app/com.valvesoftware.Steam/.local/share/Steam",
        "/usr/share/steam",
    ]
    for raw in candidates:
        if not raw:
            continue
        path = expand(raw)
        if not path.is_dir():
            continue
        resolved = path.resolve()
        if resolved not in [r.resolve() for r in roots]:
            roots.append(path)
    # ~/.steam/root or ~/.steam/steam may be symlinks to the same place; keep one.
    return roots


def steam_libraries(steam_roots: Sequence[Path] | None = None) -> list[Path]:
    roots = list(steam_roots) if steam_roots is not None else find_steam_roots()
    libraries: list[Path] = []
    for root in roots:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                data = parse_vdf(vdf).get("libraryfolders", {})
                for entry in data.values():
                    if isinstance(entry, dict) and entry.get("path"):
                        path = expand(entry["path"])
                        if path.is_dir() and path.resolve() not in [p.resolve() for p in libraries]:
                            libraries.append(path)
            except (OSError, ValueError):
                pass
        if root.resolve() not in [p.resolve() for p in libraries]:
            libraries.append(root)
    return libraries


def appmanifests(libraries: Sequence[Path]) -> Iterable[Path]:
    for library in libraries:
        steamapps = library / "steamapps"
        if steamapps.is_dir():
            yield from sorted(steamapps.glob("appmanifest_*.acf"))


STEAM_RUNTIME_APPIDS = {"1161040", "1826330", "3029110", "3056000"}
STEAM_REDISTRIBUTABLE_APPIDS = {"228980"}


def steam_tool_kind(name: str, appid: str) -> str:
    """Classify a Steam app that supports games but is not itself a game."""
    lower = str(name).strip().lower()
    appid = str(appid).strip()
    if appid in STEAM_REDISTRIBUTABLE_APPIDS or "redistributable" in lower:
        return "Redistributable"
    if appid in STEAM_RUNTIME_APPIDS:
        return "Runtime"  # Lepton and anti-cheat runtimes are runners, not games.
    if lower.startswith("proton"):
        return "Proton"
    if (
        "steam linux runtime" in lower
        or "legacy steam runtime" in lower
        or lower.startswith("steamvr")
    ):
        return "Runtime"
    if "steam controller" in lower:
        return "Controller"
    if lower in {"steam.dll", "steamworks", "steam client"}:
        return "Client tool"
    return ""


def is_tool_app(name: str, appid: str) -> bool:
    return bool(steam_tool_kind(name, appid))


def is_library_game(game: dict[str, Any]) -> bool:
    """Hide Steam dependency records that older imports may have saved as games."""
    return not is_tool_app(
        str(game.get("name") or ""), str(game.get("steam_appid") or "")
    )


def describe_command(cmd: Sequence[str | Path], env: dict[str, str] | None = None) -> str:
    prefix = ""
    if env:
        interesting = {
            k: v for k, v in env.items()
            if k in {
                "WINEPREFIX", "WINEARCH", "WINEDEBUG", "STEAM_COMPAT_DATA_PATH",
                "STEAM_COMPAT_INSTALL_PATH", "STEAM_COMPAT_CLIENT_INSTALL_PATH",
                "LEPTON_CONTEXT", "APP_PATH", "IS_PARENT", "APP_WANTS_FLATSCREEN",
                "QEMU_LD_PREFIX", "MANGOHUD", "ENABLE_VKBASALT",
                "DXVK_HUD", "PROTON_ENABLE_NVAPI", "__GL_SHADER_DISK_CACHE_PATH",
            }
        }
        prefix = " ".join(f"{k}={v!r}" for k, v in sorted(interesting.items())) + " "
    return prefix + " ".join(shlex.quote(str(part)) for part in cmd)


def touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def wait(seconds: float) -> None:
    time.sleep(seconds)
