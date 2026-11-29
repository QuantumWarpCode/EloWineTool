"""Read-only upstream runner availability metadata.

This module queries only known release-metadata endpoints (or the bundled
catalog in offline mode). It never downloads archives, installs, updates,
removes runners, writes files, or mutates ``Runner`` objects. Results are held
in memory for a single invocation.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any, Callable, Iterable
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .catalog import load_catalog, variant_key, version_key
from .models import RUNNER_TYPES, Runner
from .utils import EWTError, now_iso

MAX_METADATA_BYTES = 1_048_576
Opener = Callable[[str, float], bytes]


@dataclass(frozen=True)
class ReleaseSource:
    """A curated metadata-only source for upstream runner releases."""

    key: str
    runner_type: str
    label: str
    parser: str
    url: str
    source_id: str
    version_pattern: str
    release_base: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReleaseInfo:
    source: str
    runner_type: str
    version: str
    tag: str = ""
    release_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SourceStatus:
    key: str
    label: str
    ok: bool
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AvailabilityReport:
    checked_at: str
    sources: tuple[SourceStatus, ...]
    releases: tuple[ReleaseInfo, ...]
    offline: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["sources"] = [source.to_dict() for source in self.sources]
        data["releases"] = [release.to_dict() for release in self.releases]
        return data


@dataclass(frozen=True)
class RunnerComparison:
    runner_id: str
    name: str
    runner_type: str
    installed_version: str
    latest_version: str
    status: str
    source: str
    release_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


RELEASE_SOURCES = (
    ReleaseSource(
        key="wine",
        runner_type="wine",
        label="Wine",
        parser="winehq_rss",
        url="https://www.winehq.org/news/rss",
        source_id="winehq",
        version_pattern=r"^Wine\s+(\d+(?:\.\d+)+)\s+Released$",
        note="WineHQ release announcements; Wine-GE and other variants are not compared.",
    ),
    ReleaseSource(
        key="proton-ge",
        runner_type="proton-ge",
        label="GE-Proton",
        parser="github_tags",
        url="https://api.github.com/repos/GloriousEggroll/proton-ge-custom/tags?per_page=100",
        source_id="github:proton-ge-custom",
        version_pattern=r"^GE-Proton(\d+-\d+)$",
        release_base="https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/",
    ),
    ReleaseSource(
        key="wine-ge",
        runner_type="wine-ge",
        label="Wine-GE",
        parser="github_tags",
        url="https://api.github.com/repos/GloriousEggroll/wine-ge-custom/tags?per_page=100",
        source_id="github:wine-ge-custom",
        version_pattern=r"^GE-Proton(\d+-\d+)$",
        release_base="https://github.com/GloriousEggroll/wine-ge-custom/releases/tag/",
        note="The upstream Wine-GE repository is archived; entries are historical.",
    ),
)


def _short(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def _version_tuple(value: str) -> tuple[tuple[int, Any], ...]:
    parts = re.split(r"[-_.]", str(value or "").strip().lower())
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts if part
    )


def _default_opener(url: str, timeout: float) -> bytes:
    request = Request(url, headers={
        "User-Agent": "elowinetool/runner-availability",
        "Accept": "application/json, application/vnd.github+json, application/rss+xml",
    })
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - curated https URLs
        data = response.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise EWTError("metadata response is too large")
    return data


def parse_github_tags(payload: bytes, source: ReleaseSource) -> list[ReleaseInfo]:
    """Parse a GitHub tags metadata response into advisory release records."""
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EWTError(f"{source.label}: invalid tag metadata ({exc})") from exc
    if isinstance(data, dict):
        message = _short(data.get("message"), 160)
        raise EWTError(f"{source.label}: {message or 'unexpected metadata response'}")
    if not isinstance(data, list):
        raise EWTError(f"{source.label}: tag metadata is not a list")

    pattern = re.compile(source.version_pattern)
    releases: list[ReleaseInfo] = []
    for item in data[:500]:
        if not isinstance(item, dict):
            continue
        tag = _short(item.get("name"), 120)
        match = pattern.fullmatch(tag)
        if not match:
            continue
        version = match.group(1) if match.groups() else tag
        url = _short(item.get("html_url"), 500)
        repo_root = source.release_base.split("/releases/", 1)[0]
        if not url.startswith(repo_root) and source.release_base:
            url = f"{source.release_base}{quote(tag)}"
        releases.append(ReleaseInfo(
            source=source.source_id,
            runner_type=source.runner_type,
            version=version,
            tag=tag,
            release_url=url,
        ))
    return releases


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_winehq_rss(payload: bytes, source: ReleaseSource) -> list[ReleaseInfo]:
    """Parse WineHQ release announcements without following any links."""
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise EWTError(f"{source.label}: invalid RSS metadata ({exc})") from exc
    pattern = re.compile(source.version_pattern)
    releases: list[ReleaseInfo] = []
    for item in root.iter():
        if _local_name(item.tag) != "item":
            continue
        title = ""
        link = ""
        for child in item:
            name = _local_name(child.tag)
            if name == "title" and not title:
                title = _short(child.text)
            elif name == "link" and not link:
                link = _short(child.text, 500)
        match = pattern.fullmatch(title)
        if not match:
            continue
        version = match.group(1) if match.groups() else title
        if not link.startswith("https://www.winehq.org/"):
            link = ""
        releases.append(ReleaseInfo(
            source=source.source_id,
            runner_type=source.runner_type,
            version=version,
            tag=title,
            release_url=link,
        ))
    return releases


def _dedupe(releases: Iterable[ReleaseInfo]) -> tuple[ReleaseInfo, ...]:
    best: dict[tuple[str, str], ReleaseInfo] = {}
    for release in releases:
        key = (release.source, release.version)
        current = best.get(key)
        if current is None or _version_tuple(release.tag) > _version_tuple(current.tag):
            best[key] = release
    grouped: dict[str, list[ReleaseInfo]] = {}
    for release in best.values():
        grouped.setdefault(release.source, []).append(release)
    ordered: list[ReleaseInfo] = []
    for source in sorted(grouped):
        items = sorted(
            grouped[source], key=lambda item: _version_tuple(item.version), reverse=True,
        )
        ordered.extend(items[:20])
    return tuple(ordered)


def validate_sources(sources: Iterable[ReleaseSource] = RELEASE_SOURCES) -> None:
    """Guard the curated registry against accidental executable URLs."""
    seen: set[str] = set()
    for source in sources:
        if source.runner_type not in RUNNER_TYPES:
            raise EWTError(f"Unknown runner type {source.runner_type!r} for {source.key}")
        if source.parser not in {"github_tags", "winehq_rss"}:
            raise EWTError(f"Unknown metadata parser {source.parser!r} for {source.key}")
        if not source.url.startswith("https://") or source.key in seen:
            raise EWTError(f"Invalid or duplicate availability source {source.key!r}")
        lowered = source.url.lower()
        if any(marker in lowered for marker in ("/releases/download/", ".tar.gz", ".zip", ".exe", ".appimage")):
            raise EWTError(f"Availability source {source.key!r} points at a payload")
        if urlsplit(source.url).hostname not in {"api.github.com", "www.winehq.org"}:
            raise EWTError(f"Availability source {source.key!r} is not a known official host")
        if source.parser == "github_tags":
            base_host = urlsplit(source.release_base).hostname
            if base_host != "github.com" or not source.release_base.startswith("https://"):
                raise EWTError(f"Availability source {source.key!r} has an invalid release page")
        seen.add(source.key)


def fetch_releases(
    sources: Iterable[ReleaseSource] = RELEASE_SOURCES,
    *,
    opener: Opener | None = None,
    timeout: float = 15.0,
) -> AvailabilityReport:
    """Fetch release metadata only; per-source failures are reported, not raised."""
    registry = tuple(sources)
    validate_sources(registry)
    read = opener or _default_opener
    statuses: list[SourceStatus] = []
    releases: list[ReleaseInfo] = []
    for source in registry:
        try:
            payload = read(source.url, timeout)
            parsed = parse_release_payload(payload, source)
            statuses.append(SourceStatus(source.key, source.label, True))
            releases.extend(parsed)
        except Exception as exc:  # noqa: BLE001 - one offline source must not abort the check
            statuses.append(SourceStatus(source.key, source.label, False, _short(exc, 200)))
    return AvailabilityReport(
        checked_at=now_iso(),
        sources=tuple(statuses),
        releases=_dedupe(releases),
    )


def parse_release_payload(payload: bytes, source: ReleaseSource) -> list[ReleaseInfo]:
    if source.parser == "github_tags":
        return parse_github_tags(payload, source)
    if source.parser == "winehq_rss":
        return parse_winehq_rss(payload, source)
    raise EWTError(f"Unknown metadata parser {source.parser!r}")


def catalog_releases() -> AvailabilityReport:
    """Build a read-only report from the bundled catalog, without network access."""
    releases: list[ReleaseInfo] = []
    for runner in load_catalog():
        if runner.type not in {"wine", "proton", "proton-ge", "wine-ge"}:
            continue
        version = version_key(runner.version, runner.type)
        if not version:
            continue
        source_id = f"catalog:{runner.source or 'runner-catalog'}"
        releases.append(ReleaseInfo(
            source=source_id,
            runner_type=runner.type,
            version=version,
            tag=runner.version,
        ))
    return AvailabilityReport(
        checked_at=now_iso(),
        sources=(SourceStatus("catalog", "Bundled runner catalog", True, "offline snapshot"),),
        releases=_dedupe(releases),
        offline=True,
    )


def _comparison_types(runner: Runner) -> tuple[str, ...]:
    """Map a host runner variant to the advisory sources it can compare with."""
    variant = variant_key(runner)
    if runner.type == "wine":
        return ("wine",) if variant in {"wine", "system"} else ()
    if runner.type == "proton":
        return (
            ("proton",)
            if variant in {"proton", "experimental", "hotfix", "next"}
            else ()
        )
    if runner.type in {"proton-ge", "wine-ge"}:
        return (runner.type,)
    return ()


def _installed_version_token(runner: Runner) -> str:
    """Prefer the GE build tag in the runner name for Wine-GE installations."""
    if runner.type == "wine-ge":
        match = re.search(
            r"(?:proton|ge)[-_]?(\d+(?:[-.]\d+)*)",
            f"{runner.name} {runner.id}",
            re.IGNORECASE,
        )
        if match:
            return match.group(1)
    return version_key(runner.version, runner.type)


def compare_installed(
    report: AvailabilityReport,
    installed: Iterable[Runner],
) -> list[RunnerComparison]:
    """Compare installed runners against advisory releases without mutating them."""
    by_type: dict[str, list[ReleaseInfo]] = {}
    for release in report.releases:
        by_type.setdefault(release.runner_type, []).append(release)

    comparisons: list[RunnerComparison] = []
    matched_sources: set[str] = set()
    for runner in installed:
        if not runner.installed:
            continue
        candidates = [
            release
            for runner_type in _comparison_types(runner)
            for release in by_type.get(runner_type, [])
        ]
        if not candidates:
            continue
        latest = max(candidates, key=lambda release: _version_tuple(release.version))
        matched_sources.update(release.source for release in candidates)
        current = _installed_version_token(runner)
        if not current or not latest.version:
            status = "unknown"
        elif _version_tuple(latest.version) > _version_tuple(current):
            status = "update-available"
        elif _version_tuple(latest.version) == _version_tuple(current):
            status = "current"
        else:
            status = "newer-than-source"
        comparisons.append(RunnerComparison(
            runner_id=runner.id,
            name=runner.name,
            runner_type=runner.type,
            installed_version=runner.version,
            latest_version=latest.version,
            status=status,
            source=latest.source,
            release_url=latest.release_url,
        ))

    seen_sources = {item.source for item in comparisons}
    for source in sorted({release.source for release in report.releases}):
        if source in seen_sources or source in matched_sources:
            continue
        latest = next(release for release in report.releases if release.source == source)
        comparisons.append(RunnerComparison(
            runner_id="",
            name=source,
            runner_type=latest.runner_type,
            installed_version="",
            latest_version=latest.version,
            status="not-installed",
            source=source,
            release_url=latest.release_url,
        ))
    return comparisons


def check_installed(
    installed: Iterable[Runner],
    *,
    offline: bool = False,
    timeout: float = 15.0,
    opener: Opener | None = None,
) -> tuple[AvailabilityReport, list[RunnerComparison]]:
    """Convenience helper returning a report and read-only comparisons."""
    report = catalog_releases() if offline else fetch_releases(opener=opener, timeout=timeout)
    return report, compare_installed(report, installed)


def describe_availability(
    report: AvailabilityReport,
    comparisons: list[RunnerComparison],
) -> str:
    """Human-readable summary with no filesystem paths or payload URLs."""
    lines = [
        f"Checked: {report.checked_at}",
        "Sources: " + (
            ", ".join(
                f"{source.key}={'ok' if source.ok else source.error or 'failed'}"
                for source in report.sources
            ) or "none"
        ),
    ]
    if comparisons:
        for item in comparisons:
            lines.append(
                f"{item.runner_type}: {item.name or item.source} "
                f"{item.installed_version or '-'} -> {item.latest_version or '-'} "
                f"({item.status})"
            )
    else:
        lines.append("No comparable installed runners were found.")
    lines.append("Read-only check: nothing was downloaded, installed, or changed.")
    return "\n".join(lines)
