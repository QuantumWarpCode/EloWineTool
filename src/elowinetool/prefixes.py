"""Prefix lifecycle helpers."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .launcher import run_prefix_tool
from .models import PREFIX_TYPES, WINE_TYPES, Runner
from .paths import Paths
from .settings import Settings
from .store import Store
from .utils import EWTError, expand, slugify


def default_prefix_path(settings: Settings, name: str) -> Path:
    return expand(settings.get("prefixes_dir")) / slugify(name)


def create_prefix(
    name: str,
    store: Store,
    settings: Settings,
    paths: Paths,
    runners: list[Runner],
    runner_id: str | None = None,
    arch: str = "win64",
    path: str | None = None,
) -> dict[str, Any]:
    if store.resolve_prefix(name):
        raise EWTError(f"A prefix named {name!r} already exists")

    runner = _choose_runner(runners, runner_id, settings)
    if runner.type not in PREFIX_TYPES:
        raise EWTError("Prefixes can only be created with Wine or Proton runners")

    prefix_id = store.unique_id(slugify(name), store.prefixes())
    prefix_path = expand(path) if path else expand(settings.get("prefixes_dir")) / prefix_id
    if prefix_path.exists() and (not prefix_path.is_dir() or any(prefix_path.iterdir())):
        raise EWTError(f"Prefix directory is not empty: {prefix_path}")
    prefix_existed = prefix_path.exists()
    prefix_path.mkdir(parents=True, exist_ok=True)

    prefix = {
        "id": prefix_id,
        "name": name,
        "path": str(prefix_path),
        "arch": arch,
        "runner_id": runner.id,
        "notes": "",
    }
    tools = _tools(runners)
    try:
        proc = run_prefix_tool(runner, prefix, "wineboot", ["-u"], settings, tools, timeout=240)
    except EWTError as exc:
        if not prefix_existed:
            shutil.rmtree(prefix_path, ignore_errors=True)
        raise EWTError(f"Failed to initialize prefix: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if not prefix_existed:
            shutil.rmtree(prefix_path, ignore_errors=True)
        raise EWTError(
            f"Failed to initialize prefix (status {proc.returncode})"
            + (f": {detail}" if detail else "")
        )
    prefix_id = store.add_prefix(prefix)
    return store.get_prefix(prefix_id)


def delete_prefix(
    prefix_id: str, store: Store, remove_files: bool = True, force: bool = False
) -> None:
    prefix = store.get_prefix(prefix_id)
    if not prefix:
        raise EWTError(f"Unknown prefix {prefix_id!r}")
    if remove_files and (force or not prefix.get("external")):
        path = expand(prefix["path"])
        if path.is_dir():
            shutil.rmtree(path)
    store.remove_prefix(prefix_id)


def prefix_paths(prefix: dict[str, Any]) -> dict[str, Path]:
    root = expand(prefix["path"])
    # Proton keeps the Wine prefix inside <compat data>/pfx.
    if (root / "pfx" / "drive_c").is_dir() and not (root / "drive_c").is_dir():
        root = root / "pfx"
    drive_c = root / "drive_c"
    windows = drive_c / "windows"
    arch = prefix.get("arch", "win64")
    system32 = windows / ("system32" if arch == "win64" else "system32")
    syswow64 = windows / "syswow64"
    return {
        "prefix": root,
        "drive_c": drive_c,
        "windows": windows,
        "system32": system32,
        "syswow64": syswow64,
        "users": drive_c / "users",
    }


def describe_prefix(prefix: dict[str, Any]) -> str:
    paths = prefix_paths(prefix)
    return "\n".join(f"  {key:<10} {value}" for key, value in paths.items())


def _choose_runner(runners: list[Runner], runner_id: str | None, settings: Settings) -> Runner:
    wanted = runner_id or settings.get("default_runner_id")
    if wanted:
        runner = next((r for r in runners if r.id == wanted), None)
        if not runner:
            raise EWTError(f"Unknown runner {wanted!r}")
        if not runner.installed or not runner.enabled:
            state = "uninstalled" if not runner.installed else "disabled"
            raise EWTError(f"Runner {runner.name} {runner.version} is {state}")
        return runner
    for preferred in ("wine-system", "proton-experimental"):
        runner = next(
            (r for r in runners if r.id == preferred and r.type in PREFIX_TYPES and r.installed and r.enabled),
            None,
        )
        if runner:
            return runner
    for preferred_type in ("proton-ge", *PREFIX_TYPES):
        runner = next(
            (r for r in runners if r.type == preferred_type and r.installed and r.enabled),
            None,
        )
        if runner:
            return runner
    raise EWTError("No installed Wine or Proton runner available")


def _tools(runners: list[Runner]) -> dict[str, str]:
    import shutil

    result: dict[str, str] = {}
    for name in ("wineboot", "winetricks", "regedit", "cmd"):
        found = shutil.which(name)
        if found:
            result[name] = found
    for runner in runners:
        if runner.type in WINE_TYPES and runner.directory:
            for name in ("wineboot", "winetricks", "regedit", "cmd"):
                candidate = runner.directory / name
                if candidate.exists() and name not in result:
                    result[name] = str(candidate)
    return result
