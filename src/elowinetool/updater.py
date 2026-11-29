"""Fetch and install the latest EloWineTool GitHub Release."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import urlparse

from . import __version__
from .paths import Paths
from .utils import EWTError

REPOSITORY = "QuantumWarpCode/EloWineTool"
RELEASE_API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
USER_AGENT = f"elowinetool/{__version__}"
TIMEOUT = 30
MAX_DOWNLOAD = 64 * 1024 * 1024
_VERSION_RE = re.compile(r"^\s*version\s*=\s*[\"']([^\"']+)[\"']", re.MULTILINE)
_TAG_VERSION_RE = re.compile(r"^v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$", re.IGNORECASE)
_RELEASE_HOSTS = {"api.github.com", "github.com", "codeload.github.com"}

Log = Callable[[str], None]


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata for the latest published GitHub Release."""

    version: str
    tag: str
    tarball_url: str
    url: str


@dataclass(frozen=True)
class UpdatePackage:
    """A downloaded, not-yet-installed GitHub Release."""

    version: str
    archive: bytes
    url: str = RELEASES_URL


@dataclass(frozen=True)
class UpdateResult:
    """Outcome of applying a downloaded update."""

    previous_version: str
    installed_version: str
    url: str = RELEASES_URL


def _no_log(_message: str) -> None:
    return None


def _fetch(url: str, *, accept: str | None = None) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except OSError as exc:
        raise EWTError(f"Could not download {url}: {exc}") from exc
    if len(data) > MAX_DOWNLOAD:
        raise EWTError("Update download is too large")
    return data


def _parse_version(text: str) -> str:
    match = _VERSION_RE.search(text)
    if not match:
        raise EWTError("Downloaded pyproject.toml does not contain a version")
    return match.group(1).strip()


def _version_from_tag(tag: str) -> str:
    match = _TAG_VERSION_RE.fullmatch(tag.strip())
    if not match:
        raise EWTError(f"Latest GitHub Release has an unsupported tag {tag!r}")
    return match.group(1)


def fetch_release() -> ReleaseInfo:
    """Read metadata for the latest published GitHub Release."""
    raw = _fetch(RELEASE_API_URL, accept="application/vnd.github+json")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EWTError("Could not parse GitHub Release metadata") from exc
    if not isinstance(data, dict):
        raise EWTError("GitHub Release metadata is not an object")

    tag = str(data.get("tag_name") or "")
    version = _version_from_tag(tag)
    tarball_url = str(data.get("tarball_url") or "")
    parsed = urlparse(tarball_url)
    if parsed.scheme != "https" or (parsed.hostname or "") not in _RELEASE_HOSTS:
        raise EWTError("Latest GitHub Release has no usable source archive")
    release_url = str(data.get("html_url") or f"{RELEASES_URL}/tag/{tag}")
    return ReleaseInfo(
        version=version,
        tag=tag,
        tarball_url=tarball_url,
        url=release_url,
    )


def fetch_remote_version() -> str:
    """Read the version from the latest published GitHub Release."""
    return fetch_release().version


def download_update() -> UpdatePackage:
    """Fetch the latest release version and its source archive."""
    release = fetch_release()
    return UpdatePackage(
        version=release.version,
        archive=_fetch(release.tarball_url),
        url=release.url,
    )


def _member_parts(member: tarfile.TarInfo) -> tuple[str, ...]:
    parts = PurePosixPath(member.name).parts
    if parts and parts[0] == ".":
        parts = parts[1:]
    return parts


def _safe_members(archive: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = archive.getmembers()
    if not members:
        raise EWTError("Update archive is empty")
    roots = {parts[0] for member in members if (parts := _member_parts(member))}
    if len(roots) != 1:
        raise EWTError("Unexpected layout in update archive")
    safe: list[tarfile.TarInfo] = []
    for member in members:
        parts = _member_parts(member)
        if not parts:
            continue
        if PurePosixPath(member.name).is_absolute() or ".." in parts:
            raise EWTError("Unsafe path in update archive")
        if member.issym() or member.islnk() or member.isdev():
            raise EWTError("Unsupported file type in update archive")
        if member.isfile() or member.isdir():
            safe.append(member)
    return safe


def _extract_project(archive_bytes: bytes, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
            safe = _safe_members(archive)
            root_name = next(iter({parts[0] for member in safe if (parts := _member_parts(member))}))
            try:
                archive.extractall(destination, members=safe, filter="data")
            except TypeError:  # Python 3.10 has no extraction filter argument
                archive.extractall(destination, members=safe)
    except (tarfile.TarError, OSError) as exc:
        raise EWTError(f"Could not read update archive: {exc}") from exc
    root = destination / root_name
    candidates = [root, *sorted(path for path in root.iterdir() if path.is_dir())]
    for candidate in candidates:
        if (candidate / "pyproject.toml").is_file() and (candidate / "src/elowinetool/__init__.py").is_file():
            return candidate
    raise EWTError("Update archive does not contain EloWineTool")


def _run_command(command: list[str]) -> str:
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True)
    except OSError as exc:
        raise EWTError(f"Could not run {Path(command[0]).name}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise EWTError(f"{Path(command[0]).name} failed: {detail or f'exit code {result.returncode}'}")
    return result.stdout.strip()


def _refresh_caches(paths: Paths, log: Log) -> None:
    icon_theme = paths.data.parent / "icons/hicolor"
    for tool, args in (
        ("update-desktop-database", [str(paths.desktop_dir)]),
        ("gtk-update-icon-cache", ["-f", "-t", str(icon_theme)]),
    ):
        if not shutil.which(tool):
            continue
        try:
            _run_command([tool, *args])
        except EWTError as exc:
            log(f"Skipped {tool} cache refresh: {exc}")


def _install_desktop_assets(project: Path, paths: Paths, pipx: str, log: Log) -> None:
    bin_dir = _run_command([pipx, "environment", "--value", "PIPX_BIN_DIR"])
    if not bin_dir:
        raise EWTError("pipx did not report PIPX_BIN_DIR")
    desktop = project / "share/applications/elowinetool.desktop"
    if desktop.is_file():
        text = desktop.read_text(encoding="utf-8")
        text = text.replace("Exec=ewt gui", f"Exec={bin_dir}/ewt gui")
        text = text.replace("TryExec=ewt", f"TryExec={bin_dir}/ewt")
        target = paths.desktop_dir / "elowinetool.desktop"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        log("Updated desktop entry")
    icon = project / "share/icons/hicolor/scalable/apps/elowinetool.svg"
    if icon.is_file():
        target = paths.data.parent / "icons/hicolor/scalable/apps/elowinetool.svg"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon, target)
        log("Updated application icon")
    _refresh_caches(paths, log)


def install_update(package: UpdatePackage, paths: Paths, log: Log | None = None) -> UpdateResult:
    """Reinstall EloWineTool from a downloaded GitHub Release archive."""
    log = log or _no_log
    pipx = shutil.which("pipx")
    if not pipx:
        raise EWTError("pipx is required to apply updates")
    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="update-", dir=paths.cache_dir) as tmp:
        project = _extract_project(package.archive, Path(tmp) / "source")
        project_version = _parse_version((project / "pyproject.toml").read_text(encoding="utf-8"))
        if project_version != package.version:
            raise EWTError("Downloaded archive version does not match the release tag")
        log(f"Installing EloWineTool {package.version} with pipx")
        _run_command([pipx, "install", "--system-site-packages", "--force", str(project)])
        log("Updating desktop integration")
        _install_desktop_assets(project, paths, pipx, log)
    return UpdateResult(
        previous_version=__version__,
        installed_version=package.version,
        url=package.url,
    )


def apply_github_update(paths: Paths, log: Log | None = None) -> UpdateResult:
    """Fetch and install the latest GitHub Release in one step."""
    return install_update(download_update(), paths, log)
