"""Bundled catalog of known runner versions, including versions not installed.

The catalog is deliberately separate from discovery: discovery finds binaries on
this machine, while the catalog describes versions EloWineTool knows how to use.
Missing versions are exposed as disabled runners with status="uninstalled" so
the CLI and GUI can show them without making them launchable. The catalog also
marks one sensible current version per family as recommended so the GUI can
hide older builds that there is generally no reason to downgrade to.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from .models import PROTON_TYPES, WINE_TYPES, Runner


CATALOG_FILE = Path(__file__).with_name("runner_catalog.json")
MISSING_BINARY = Path("uninstalled")
_VERSION_TOKEN = re.compile(r"\bv?(\d+(?:\.\d+)*(?:[a-z]+)?(?:[-_][A-Za-z0-9.]+)*)", re.IGNORECASE)

# Variants that need to be distinguished even when they share a Wine version.
_VARIANT_MARKERS = (
    "kron4ek", "protosoda", "caffe", "vaniglia", "lutris", "wine-ge",
    "soda", "cachyos", "proton-em", "dw-proton", "dwproton",
    "experimental", "hotfix", "next", "system",
)

# Builds that are not good general-purpose recommendations. Installed versions
# are always recommended regardless of these markers.
_RECOMMENDATION_BLOCKERS = (
    "nightly", "alpha", "beta", "rc", "tkg", "fshack", "lol",
    "test", "devel", "development", "git",
)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _tail_after(value: str, markers: tuple[str, ...]) -> str:
    lowered = value.lower()
    for marker in markers:
        position = lowered.find(marker)
        if position >= 0:
            lowered = lowered[position + len(marker):]
    return lowered


def _version_key(value: str, runner_type: str = "") -> str:
    """Extract a comparable version token without collapsing distinct releases."""
    raw = str(value or "").lower().strip()
    if not raw:
        return ""
    if runner_type == "proton-ge" or "ge-proton" in raw:
        tail = _tail_after(raw, ("ge-proton",))
    elif runner_type in PROTON_TYPES or "proton-" in raw:
        tail = _tail_after(raw, ("proton-",))
    elif runner_type == "steamtinkerlaunch" or "steamtinkerlaunch" in raw:
        tail = _tail_after(raw, ("steamtinkerlaunch-v", "steamtinkerlaunch-"))
    elif runner_type in WINE_TYPES:
        tail = _tail_after(raw, ("wine-", "proton"))
    else:
        tail = raw
    match = _VERSION_TOKEN.search(tail)
    if not match and tail != raw:
        match = _VERSION_TOKEN.search(raw)
    if not match:
        return ""
    token = match.group(1).strip("-_.")
    token = re.sub(r"[-_](?:stable|release|final)$", "", token)
    token = re.sub(r"-(\d+)[a-z]$", r"-\1", token)
    return token.lstrip("v") if token.startswith("v") else token


def _variant_key(runner: Runner) -> str:
    if runner.type not in WINE_TYPES | PROTON_TYPES:
        return runner.type
    text = f"{runner.name} {runner.id}".lower()
    if "cachyos" in text or "chachyos" in text:
        return "cachyos"
    if "dw-proton" in text or "dwproton" in text:
        return "dw-proton"
    for marker in _VARIANT_MARKERS:
        if marker in text:
            return marker
    return runner.type


# Public aliases for read-only consumers such as the availability checker.
version_key = _version_key
variant_key = _variant_key


def _recommendation_group(runner: Runner) -> str:
    """Group versions where only the newest one is worth recommending."""
    if runner.type == "proton":
        text = f"{runner.id} {runner.name}".lower()
        for marker, group in (
            ("kron4ek", "proton-kron4ek"),
            ("cachyos", "proton-cachyos"),
            ("chachyos", "proton-cachyos"),
            ("proton-em", "proton-em"),
            ("dw-proton", "proton-dw"),
            ("dwproton", "proton-dw"),
            ("experimental", "proton-experimental"),
            ("hotfix", "proton-hotfix"),
            ("next", "proton-next"),
        ):
            if marker in text:
                return group
        return "proton-official"
    if runner.type in {"wine", "caffe", "vaniglia", "lutris-wine", "wine-ge", "soda", "protosoda", "wine-staging"}:
        return runner.type
    return runner.type


def _recommendation_blocked(runner: Runner) -> bool:
    if runner.installed:
        # Anything the user already installed is a usable runner, even if it
        # came from a testing channel. It can still be superseded by a newer
        # version in the same group.
        return False
    text = f"{runner.id} {runner.name} {runner.version}".lower()
    group = _recommendation_group(runner)
    if runner.type == "browser":
        # Browser commands are alternatives, not newer/older versions.
        return True
    if runner.type in {"wine", "wine-staging", "caffe", "vaniglia", "lutris-wine", "soda", "protosoda"}:
        if "experimental" in text or "proton" in text:
            return True
    if group in {"proton-kron4ek", "proton-cachyos", "proton-em"} and "exp" in text:
        return True
    return any(token in text for token in _RECOMMENDATION_BLOCKERS)


def _recommendation_sort_key(runner: Runner) -> tuple[tuple[int, int | str], ...]:
    # Prefer the display version: installed Proton versions carry build
    # timestamps that must not outrank the actual 11.0 / 10.0 version number.
    version = (
        _version_key(runner.name, runner.type)
        or _version_key(runner.version, runner.type)
        or runner.name.lower()
    )
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part)
        for part in re.findall(r"\d+|[a-z]+", version.lower())
    )


def mark_recommended(runners: Iterable[Runner]) -> list[Runner]:
    """Flag only the newest sensible version per family, installed or not."""
    items = list(runners)
    for runner in items:
        runner.recommended = False

    # (version key, installed-first tie break, runner)
    best: dict[str, tuple[tuple[tuple[int, int | str], ...], int, Runner]] = {}
    for runner in items:
        if _recommendation_blocked(runner):
            continue
        group = _recommendation_group(runner)
        key = _recommendation_sort_key(runner)
        priority = 1 if runner.installed else 0
        current = best.get(group)
        if current is None or (key, priority) > (current[0], current[1]):
            best[group] = (key, priority, runner)
    for _key, _priority, runner in best.values():
        runner.recommended = True
    return items


def filter_runners(
    runners: Iterable[Runner],
    *,
    installed_only: bool = False,
    recommended_only: bool = False,
) -> list[Runner]:
    """Apply the Runners tab filters; filters combine when both are enabled."""
    result = list(runners)
    if installed_only:
        result = [runner for runner in result if runner.installed]
    if recommended_only:
        result = [runner for runner in result if runner.recommended]
    return result


def _runner_keys(runner: Runner) -> set[str]:
    keys: set[str] = set()
    for value in (runner.name, runner.version):
        key = _version_key(value, runner.type)
        if key:
            keys.add(key)
    return keys


def _runner_signature(runner: Runner) -> tuple[str, str, frozenset[str], str, bool]:
    return (
        _variant_key(runner),
        _slug(runner.id),
        frozenset(_runner_keys(runner)),
        str(runner.name or "").lower(),
        runner.installed,
    )


def _signature_matches(
    installed: tuple[str, str, frozenset[str], str, bool],
    catalog: tuple[str, str, frozenset[str], str, bool],
) -> bool:
    if installed[0] != catalog[0]:
        return False
    if installed[1] == catalog[1]:
        return True
    if installed[4] and not catalog[4] and not catalog[2] and installed[3] == catalog[3]:
        # A catalog entry with no numeric version (browser variants, for
        # example) is the same runner when its name matches.
        return True
    return bool(installed[2] & catalog[2])


def _same_runner(installed: Runner, catalog: Runner) -> bool:
    return _signature_matches(_runner_signature(installed), _runner_signature(catalog))


def load_catalog() -> list[Runner]:
    """Return catalog-only runners marked as uninstalled."""
    if not CATALOG_FILE.is_file():
        return []
    try:
        payload = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    runners: list[Runner] = []
    for item in payload.get("entries", []):
        notes = str(item.get("notes") or "").strip()
        if notes:
            notes += " "
        runners.append(Runner(
            id=str(item.get("id") or "catalog-runner"),
            name=str(item.get("name") or "Unknown runner"),
            type=str(item.get("type") or "runtime"),
            binary=MISSING_BINARY,
            version=str(item.get("version") or ""),
            source=str(item.get("source") or "catalog"),
            enabled=False,
            notes=notes + "Not installed.",
            status="uninstalled",
            recommended=False,
        ))
    return mark_recommended(runners)


def merge_catalog(installed: Iterable[Runner], catalog: Iterable[Runner] | None = None) -> list[Runner]:
    """Return installed runners plus catalog versions missing from the system."""
    installed_runners = list(installed)
    result = list(installed_runners)
    for runner in result:
        runner.status = "installed"
    catalog_runners = list(catalog) if catalog is not None else load_catalog()
    if not catalog_runners:
        return result

    seen_ids = {_slug(runner.id) for runner in result}
    installed_index: dict[str, list[tuple[str, str, frozenset[str], str, bool]]] = {}
    for runner in installed_runners:
        signature = _runner_signature(runner)
        installed_index.setdefault(signature[0], []).append(signature)
    for entry in sorted(catalog_runners, key=lambda item: (item.type, item.name, item.version)):
        # Only compare against discovered installations. Comparing against
        # entries already added from the catalog would hide distinct builds
        # that happen to normalize to the same version number.
        entry_signature = _runner_signature(entry)
        if any(
            _signature_matches(signature, entry_signature)
            for signature in installed_index.get(entry_signature[0], [])
        ):
            continue
        candidate = _slug(entry.id)
        index = 2
        while candidate in seen_ids:
            candidate = f"{_slug(entry.id)}-{index}"
            index += 1
        entry.id = candidate
        entry.enabled = False
        entry.status = "uninstalled"
        seen_ids.add(candidate)
        result.append(entry)
    return mark_recommended(result)
