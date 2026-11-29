#!/usr/bin/env python3
"""Generate the bundled runner version catalog.

Sources:
- Bottles' locally cached component catalog for Wine/Proton-family builds.
- Public upstream tag lists for tools that do not have a local component catalog.
- Small static lists for tools whose release history is not exposed by a tag API.

This script is a maintenance tool; EloWineTool only reads the generated JSON.
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "src" / "elowinetool" / "runner_catalog.json"
BOTTLES_CATALOG_ROOT = Path.home() / ".local/share/bottles/temp/repositories/components"


def find_bottles_catalog() -> Path:
    """Use the newest locally cached Bottles component catalog, if present."""
    if not BOTTLES_CATALOG_ROOT.is_dir():
        return BOTTLES_CATALOG_ROOT / "catalog.yml"
    candidates = sorted(
        BOTTLES_CATALOG_ROOT.glob("*/catalog.yml"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else BOTTLES_CATALOG_ROOT / "catalog.yml"


def slugify(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return text or "runner"


def entry(runner_id: str, name: str, runner_type: str, version: str, source: str, notes: str) -> dict:
    return {
        "id": slugify(runner_id),
        "name": name,
        "type": runner_type,
        "version": version,
        "source": source,
        "notes": notes,
    }


def read_bottles_catalog(path: Path) -> dict[str, dict[str, str]]:
    """Read the small subset of Bottles' generated YAML that we need."""
    result: dict[str, dict[str, str]] = {}
    current: str | None = None
    if not path.is_file():
        return result
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if not raw[0].isspace() and raw.rstrip().endswith(":"):
            current = raw.rstrip()[:-1].strip()
            result[current] = {}
        elif current and ":" in raw:
            key, value = raw.strip().split(":", 1)
            result[current][key.strip()] = value.strip().strip("'\"")
    return result


def bottles_runner(name: str, meta: dict[str, str]) -> dict | None:
    if meta.get("Category") != "runners":
        return None
    low = name.lower()
    source = "bottles-components"

    if low.startswith("caffe-"):
        version = name[len("caffe-"):]
        return entry(f"caffe-{version}", f"Caffe {version}", "caffe", version, source, "Caffe build from the Bottles component catalog.")
    if low.startswith("vaniglia-"):
        version = name[len("vaniglia-"):]
        return entry(f"vaniglia-{version}", f"Vaniglia {version}", "vaniglia", version, source, "Vaniglia build from the Bottles component catalog.")
    if low.startswith("protosoda-"):
        version = name[len("protosoda-"):]
        return entry(f"protosoda-{version}", f"ProtoSoda {version}", "protosoda", version, source, "ProtoSoda build from the Bottles component catalog.")
    if low.startswith("soda-"):
        version = name[len("soda-"):]
        return entry(f"soda-{version}", f"Soda {version}", "soda", version, source, "Soda build from the Bottles component catalog.")
    if low.startswith("wine-ge-"):
        version = name[len("wine-ge-"):]
        return entry(f"wine-ge-{version}", f"Wine-GE {version}", "wine-ge", version, source, "Wine-GE build from the Bottles component catalog.")
    if low.startswith("lutris-"):
        version = name[len("lutris-"):]
        if "ge" in low:
            return entry(f"wine-ge-{version}", f"Wine-GE {version}", "wine-ge", version, source, "Lutris Wine-GE build from the Bottles component catalog.")
        return entry(f"lutris-wine-{version}", f"Lutris Wine {version}", "lutris-wine", version, source, "Lutris Wine build from the Bottles component catalog.")
    if low.startswith("kron4ek-wine-proton"):
        version = re.sub(r"^kron4ek-wine-proton-?", "", name, flags=re.IGNORECASE).replace("-amd64", "")
        return entry(f"proton-kron4ek-{version}", f"Kron4ek Proton {version}", "proton", version, source, "Kron4ek Proton build from the Bottles component catalog.")
    if low.startswith("kron4ek-wine-"):
        version = re.sub(r"^kron4ek-wine-", "", name, flags=re.IGNORECASE).replace("-amd64", "")
        staging = "staging" in low
        runner_type = "wine-staging" if staging else "wine"
        label = f"Kron4ek Wine {version}" + (" (Staging)" if staging else "")
        return entry(f"{runner_type}-kron4ek-{version}", label, runner_type, version, source, "Kron4ek Wine build from the Bottles component catalog.")
    if low.startswith(("proton-cachyos-", "proton-chachyos-")):
        prefix = "proton-cachyos-" if low.startswith("proton-cachyos-") else "proton-chachyos-"
        version = name[len(prefix):]
        return entry(f"proton-cachyos-{version}", f"Proton CachyOS {version}", "proton", version, source, "CachyOS Proton build from the Bottles component catalog.")
    if low.startswith("proton-em-"):
        version = name[len("proton-em-"):]
        return entry(f"proton-em-{version}", f"Proton EM {version}", "proton", version, source, "Proton EM build from the Bottles component catalog.")
    return None


def github_tags(repo: str) -> list[str]:
    tags: list[str] = []
    for page in range(1, 21):
        url = f"https://api.github.com/repos/{repo}/tags?per_page=100&page={page}"
        request = urllib.request.Request(url, headers={"User-Agent": "elowinetool-catalog"})
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                batch = json.load(response)
        except Exception:
            break
        if not isinstance(batch, list) or not batch:
            break
        tags.extend(str(item.get("name", "")) for item in batch)
        if len(batch) < 100:
            break
    return [tag for tag in tags if tag]


def version(tag: str) -> str:
    return tag[1:] if tag.startswith("v") else tag


def stable(tag: str, pattern: str) -> bool:
    return re.fullmatch(pattern, tag) is not None


def upstream_entries() -> list[dict]:
    result: list[dict] = []

    for tag in github_tags("GloriousEggroll/proton-ge-custom"):
        if stable(tag, r"GE-Proton\d+-\d+"):
            result.append(entry(tag, tag, "proton-ge", tag[len("GE-Proton"):], "github:proton-ge-custom", "GE-Proton release tag."))

    for tag in github_tags("dawn-winery/dwproton-mirror"):
        if stable(tag, r"dwproton-\d+\.\d+-\d+"):
            ver = tag[len("dwproton-"):]
            result.append(entry(f"dw-proton-{ver}", f"DW Proton {ver}", "proton", ver, "github:dwproton-mirror", "DW Proton release tag from the Dawn Winery GitHub mirror."))

    for tag in github_tags("luxtorpeda-dev/luxtorpeda"):
        if stable(tag, r"v?\d+(?:\.\d+)*(?:-\d+)?"):
            ver = version(tag)
            result.append(entry(f"luxtorpeda-{ver}", f"Luxtorpeda {ver}", "luxtorpeda", ver, "github:luxtorpeda", "Luxtorpeda release tag."))

    for tag in github_tags("sonic2kk/steamtinkerlaunch"):
        if stable(tag, r"v?\d+(?:\.\d+)*(?:[-.]\w+)?"):
            ver = version(tag)
            result.append(entry(f"steamtinkerlaunch-{ver}", f"SteamTinkerLaunch {ver}", "steamtinkerlaunch", ver, "github:steamtinkerlaunch", "SteamTinkerLaunch release tag."))
    result.append(entry("steamtinkerlaunch-v14.0.20250602", "SteamTinkerLaunch v14.0.20250602", "steamtinkerlaunch", "v14.0.20250602", "installed-package", "Current packaged SteamTinkerLaunch release."))

    for tag in github_tags("libretro/RetroArch"):
        if stable(tag, r"v\d+\.\d+(?:\.\d+)?"):
            ver = version(tag)
            result.append(entry(f"retroarch-{ver}", f"RetroArch {ver}", "retroarch", ver, "github:RetroArch", "RetroArch stable release tag."))

    for tag in github_tags("dolphin-emu/dolphin"):
        if stable(tag, r"\d+(?:\.\d+)*[a-z]?") and len(tag) <= 8:
            result.append(entry(f"dolphin-{tag}", f"Dolphin {tag}", "dolphin", tag, "github:dolphin", "Dolphin release/nightly tag."))

    for tag in github_tags("hrydgard/ppsspp"):
        if stable(tag, r"v\d+\.\d+(?:\.\d+)?"):
            ver = version(tag)
            result.append(entry(f"ppsspp-{ver}", f"PPSSPP {ver}", "ppsspp", ver, "github:ppsspp", "PPSSPP release tag."))

    for tag in github_tags("scummvm/scummvm"):
        if stable(tag, r"v(?:20\d{2}\.\d+\.\d+|\d+\.\d+(?:\.\d+)?)"):
            ver = version(tag)
            result.append(entry(f"scummvm-{ver}", f"ScummVM {ver}", "scummvm", ver, "github:scummvm", "ScummVM release tag."))

    for tag in github_tags("ruffle-rs/ruffle"):
        if stable(tag, r"v\d+\.\d+(?:\.\d+)?"):
            ver = version(tag)
            result.append(entry(f"ruffle-{ver}", f"Ruffle {ver}", "ruffle", ver, "github:ruffle", "Ruffle stable release tag."))

    return result


def static_entries() -> list[dict]:
    result: list[dict] = []

    proton_versions = [
        "3.7", "3.16", "4.2", "4.11", "5.0", "5.13", "6.3", "7.0", "8.0",
        "9.0", "9.0-1", "9.0-2", "9.0-3", "9.0-4",
        "10.0", "10.0-1", "10.0-2", "10.0-3", "10.0-4",
        "11.0", "11.0-1", "11.0-2", "11.0-3",
        "Experimental", "Hotfix", "Next",
    ]
    for ver in proton_versions:
        name = f"Proton {ver}"
        result.append(entry(f"proton-{ver}", name, "proton", ver, "valve-proton-changelog", "Official Steam Proton release."))

    dosbox_versions = ["0.74-3", "0.74-2", "0.74", "0.73", "0.72", "0.71", "0.65", "0.63", "0.62", "0.61", "0.60", "0.58"]
    for ver in dosbox_versions:
        result.append(entry(f"dosbox-{ver}", f"DOSBox {ver}", "dosbox", ver, "dosbox-releases", "DOSBox release."))

    for ver in ["v3.0.5", "v3.0.4", "v3.0.3", "v3.0.2", "v3.0.1", "v3.0.0"]:
        result.append(entry(f"lepton-{ver}", f"Lepton {ver}", "lepton", ver, "steam-lepton", "Lepton Steam release. ARM64-only; requires an aarch64 host."))

    for command, label in (
        ("chromium", "Chromium"), ("google-chrome", "Google Chrome"),
        ("chrome", "Chrome"), ("firefox", "Firefox"),
    ):
        result.append(entry(f"browser-{command}", label, "browser", "", "browser-command", "Browser runner for local HTML/Unity games."))

    return result


def main() -> None:
    entries: list[dict] = []
    for name, meta in read_bottles_catalog(find_bottles_catalog()).items():
        found = bottles_runner(name, meta)
        if found:
            entries.append(found)
    entries.extend(upstream_entries())
    entries.extend(static_entries())

    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for item in entries:
        key = (item["type"], item["version"].lower() or item["name"].lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda item: (item["type"], item["name"], item["version"]))

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entry_count": len(unique),
        "entries": unique,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(unique)} runner catalog entries to {OUTPUT}")


if __name__ == "__main__":
    main()
