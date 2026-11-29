"""Local cover-art lookup and caching for the GUI home grid."""

from __future__ import annotations

import fnmatch
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from . import __version__
from .paths import Paths
from .utils import expand, find_steam_roots, slugify

USER_AGENT = f"EloWineTool/{__version__}"
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
COVER_SIZE = (180, 270)
_DOWNLOAD_TIMEOUT = 6
_MISSING_TTL = 24 * 60 * 60
MINECRAFT_BEDROCK_COVER = (
    "https://cdn.thegamesdb.net/images/original/boxart/front/50424-1.jpg"
)
MINECRAFT_JAVA_COVER = (
    "https://cdn.thegamesdb.net/images/original/boxart/front/320-1.jpg"
)
APK_SPLASH_BACKGROUND_PATTERNS = (
    "res/drawable-*/start_start_screen_b_g.png",
    "res/drawable-*/splash*background*.png",
    "res/drawable-*/splash_bg.png",
)
APK_SPLASH_OVERLAY_PATTERNS = (
    "res/drawable-*/start_euclid.png",
    "res/drawable-*/splash*logo*.png",
    "res/drawable-*/logo*splash*.png",
    "res/mipmap-*/ic_launcher.png",
)
_COVER_INDEX_CACHE: dict[
    tuple[tuple[Path, int], ...],
    tuple[tuple[tuple[str, int, int], ...], list[tuple[str, int, Path]]],
] = {}


def cover_cache_dir(paths: Paths) -> Path:
    """Directory holding normalized, local cover images."""
    return paths.data / "covers"


def _cached_cover(game: dict[str, Any], paths: Paths) -> Path | None:
    game_id = slugify(str(game.get("id") or game.get("name") or "game"))
    directory = cover_cache_dir(paths)
    for suffix in IMAGE_SUFFIXES:
        candidate = directory / f"{game_id}{suffix}"
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def _explicit_cover(game: dict[str, Any]) -> Path | None:
    raw = game.get("cover") or game.get("cover_path")
    if not raw:
        return None
    candidate = Path(str(raw)).expanduser()
    return candidate if candidate.is_file() and candidate.stat().st_size > 0 else None


def _steam_roots() -> list[Path]:
    roots = list(find_steam_roots())
    roots.append(Path.home() / ".local/share/Steam")
    unique: list[Path] = []
    for root in roots:
        if root.resolve() not in [item.resolve() for item in unique]:
            unique.append(root)
    return unique


def _steam_cover(game: dict[str, Any]) -> Path | None:
    appid = str(game.get("steam_appid") or "")
    if not appid:
        return None
    for root in _steam_roots():
        cache = root / "appcache" / "librarycache"
        for name in (
            f"{appid}_library_600x900.jpg",
            f"{appid}_header.jpg",
            f"{appid}_icon.jpg",
        ):
            candidate = cache / name
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
    return None


def _match_score(stem: str, game: dict[str, Any]) -> int:
    """Score a cover filename against a game name and stable ID."""
    candidate = slugify(stem)
    if not candidate:
        return 0
    score = 0
    labels = [str(game.get("name") or ""), str(game.get("id") or "")]
    for label in labels:
        target = slugify(label)
        if not target:
            continue
        if candidate == target:
            score = max(score, 100)
        elif candidate.startswith(target) or target.startswith(candidate):
            score = max(score, 80)
        elif len(target) > 5 and target in candidate:
            score = max(score, 60)
    return score


def _cover_directories() -> list[tuple[Path, int]]:
    """Directories with launchers' own cover art, plus a priority."""
    home = Path.home()
    return [
        (home / ".local/share/lutris/coverart", 0),
        (home / ".cache/lutris/ea_app/packArt", 1),
        (home / ".cache/lutris/ea_app/keyArt", 3),
        (home / ".local/share/lutris/banners", 2),
        (home / ".config/heroic", 4),
        (home / ".local/share/heroic", 5),
    ]


def _directory_index(directories: tuple[tuple[Path, int], ...]) -> list[tuple[str, int, Path]]:
    """Index launcher cover folders once instead of rescanning them per game."""
    signature = tuple(
        (str(directory), priority, directory.stat().st_mtime_ns if directory.is_dir() else -1)
        for directory, priority in directories
    )
    cached = _COVER_INDEX_CACHE.get(directories)
    if cached is not None and cached[0] == signature:
        return cached[1]
    entries: list[tuple[str, int, Path]] = []
    for directory, priority in directories:
        if not directory.is_dir():
            continue
        try:
            candidates = sorted(directory.rglob("*"))
        except OSError:
            continue
        for candidate in candidates:
            if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES:
                entries.append((candidate.stem, priority, candidate))
    _COVER_INDEX_CACHE[directories] = (signature, entries)
    return entries


def clear_cover_caches() -> None:
    """Forget cached launcher cover indexes (mainly for tests and refreshes)."""
    _COVER_INDEX_CACHE.clear()


def _directory_cover(game: dict[str, Any]) -> Path | None:
    best: tuple[int, int, str] | None = None
    found: Path | None = None
    for stem, priority, candidate in _directory_index(tuple(_cover_directories())):
        score = _match_score(stem, game)
        if score:
            key = (-score, priority, str(candidate))
            if best is None or key < best:
                best = key
                found = candidate
    return found


def _local_executable_cover(game: dict[str, Any]) -> Path | None:
    for key in ("exe", "rom", "apk"):
        raw = game.get(key)
        if not raw:
            continue
        target = Path(str(raw)).expanduser()
        names = [f"{target.stem}{suffix}" for suffix in IMAGE_SUFFIXES]
        names += [f"cover{suffix}" for suffix in IMAGE_SUFFIXES]
        for parent in (target.parent, Path(str(game.get("workdir") or "")).expanduser()):
            if not parent.is_dir():
                continue
            for name in names:
                candidate = parent / name
                if candidate.is_file() and candidate.stat().st_size > 0:
                    return candidate
    return None


def cover_path(game: dict[str, Any], paths: Paths) -> Path | None:
    """Find an existing cover image without network access."""
    for found in (
        _explicit_cover(game),
        _cached_cover(game, paths),
        _steam_cover(game),
    ):
        if found:
            return found
    # Steam games prefer Steam's portrait library art (downloaded by
    # ensure_cover); a square icon next to the executable is not a DVD case.
    if game.get("steam_appid"):
        return None
    for found in (_directory_cover(game), _local_executable_cover(game)):
        if found:
            return found
    return None


def _minecraft_cover_url(game: dict[str, Any]) -> str | None:
    """TheGamesDB front box art for detected Minecraft editions."""
    if str(game.get("source") or "") != "minecraft":
        return None
    name = str(game.get("name") or "").lower()
    if "bedrock" in name:
        return MINECRAFT_BEDROCK_COVER
    if "java" in name:
        return MINECRAFT_JAVA_COVER
    return None


def _pixbuf_from_bytes(data: bytes) -> Any | None:
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        loader = GdkPixbuf.PixbufLoader.new()
        loader.write(data)
        loader.close()
        return loader.get_pixbuf()
    except Exception:  # noqa: BLE001 - GTK may be unavailable in headless use
        return None


def _compose_apk_splash(background: bytes, overlay: bytes) -> bytes | None:
    """Layer an APK's splash artwork onto its splash background."""
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except Exception:  # noqa: BLE001 - GTK may be unavailable in headless use
        return None
    base = _pixbuf_from_bytes(background)
    art = _pixbuf_from_bytes(overlay)
    if not base or not art:
        return None
    interp = GdkPixbuf.InterpType.BILINEAR
    width = 600
    height = max(1, round(base.get_height() * width / base.get_width()))
    base = base.scale_simple(width, height, interp)
    scale = min(width / art.get_width(), height / art.get_height())
    art_width = max(1, round(art.get_width() * scale))
    art_height = max(1, round(art.get_height() * scale))
    art = art.scale_simple(art_width, art_height, interp)
    x = (width - art_width) // 2
    y = (height - art_height) // 2
    art.composite(base, x, y, art_width, art_height, 0, 0, 1, 1, interp, 255)
    ok, data = base.save_to_bufferv("png", [], [])
    return bytes(data) if ok else None


def _apk_splash_cover(game: dict[str, Any], destination: Path) -> Path | None:
    """Extract an Android app's splash screen from its APK."""
    raw = game.get("apk") or game.get("exe")
    if not raw:
        return None
    apk = expand(str(raw))
    if not apk.is_file() or apk.suffix.lower() != ".apk":
        return None
    try:
        with zipfile.ZipFile(apk) as archive:
            names = archive.namelist()

            def largest(pattern: str) -> str | None:
                matches = [name for name in names if fnmatch.fnmatch(name, pattern)]
                return max(matches, key=lambda name: archive.getinfo(name).file_size) if matches else None

            background = next(
                (name for pattern in APK_SPLASH_BACKGROUND_PATTERNS
                 if (name := largest(pattern))),
                None,
            )
            if not background:
                return None
            data = archive.read(background)
            overlay = next(
                (name for pattern in APK_SPLASH_OVERLAY_PATTERNS
                 if (name := largest(pattern))),
                None,
            )
            if overlay:
                data = _compose_apk_splash(data, archive.read(overlay)) or data
    except (OSError, ValueError, zipfile.BadZipFile):
        return None
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return destination


def _download(url: str, destination: Path) -> bool:
    """Download an image if it has a recognizable image signature."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=_DOWNLOAD_TIMEOUT) as response:
            data = response.read(4_000_000)
    except Exception:  # noqa: BLE001 - offline and blocked networks are normal
        return False
    if not data.startswith((b"\xff\xd8", b"\x89PNG", b"RIFF", b"GIF8")):
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return True


def ensure_cover(game: dict[str, Any], paths: Paths) -> Path | None:
    """Return a cover path, fetching CDN art or extracting APK art when needed."""
    existing = cover_path(game, paths)
    if existing:
        return existing

    directory = cover_cache_dir(paths)
    directory.mkdir(parents=True, exist_ok=True)
    game_id = slugify(str(game.get("id") or game.get("name") or "game"))

    # Android apps carry their own splash artwork; no network needed.
    if game.get("apk") or game.get("waydroid_package"):
        apk_marker = directory / f"{game_id}.apk-missing"
        if apk_marker.is_file() and time.time() - apk_marker.stat().st_mtime < _MISSING_TTL:
            return None
        apk_cover = _apk_splash_cover(game, directory / f"{game_id}.png")
        if apk_cover:
            apk_marker.unlink(missing_ok=True)
            return apk_cover
        apk_marker.write_text(str(int(time.time())), encoding="utf-8")

    url = _minecraft_cover_url(game)
    appid = str(game.get("steam_appid") or "")
    if not url and not appid:
        return None

    destination = directory / f"{game_id}.jpg"
    marker = directory / f"{game_id}.missing"
    if destination.is_file() and destination.stat().st_size > 0:
        return destination
    if marker.is_file() and time.time() - marker.stat().st_mtime < _MISSING_TTL:
        return None

    urls = [url] if url else [
        f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/{filename}"
        for filename in ("library_600x900.jpg", "header.jpg")
    ]
    for candidate in urls:
        if _download(candidate, destination):
            marker.unlink(missing_ok=True)
            return destination
    marker.write_text(str(int(time.time())), encoding="utf-8")
    return _local_executable_cover(game)


def ensure_covers(
    games: list[dict[str, Any]], paths: Paths, max_workers: int = 4
) -> dict[str, Path | None]:
    """Resolve covers for several games with bounded network concurrency."""
    results: dict[str, Path | None] = {}
    pending: list[dict[str, Any]] = []
    for game in games:
        game_id = str(game.get("id") or slugify(str(game.get("name") or "game")))
        existing = cover_path(game, paths)
        results[game_id] = existing
        if not existing:
            pending.append(game)
    if not pending:
        return results
    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(pending)))) as pool:
        futures = {
            pool.submit(ensure_cover, game, paths): str(
                game.get("id") or slugify(str(game.get("name") or "game"))
            )
            for game in pending
        }
        for future in as_completed(futures):
            game_id = futures[future]
            try:
                results[game_id] = future.result()
            except Exception:  # noqa: BLE001 - one bad cover must not block the grid
                results[game_id] = None
    return results
