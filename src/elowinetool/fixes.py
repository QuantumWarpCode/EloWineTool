"""Fix recipe generation, storage and application."""

from __future__ import annotations

import json
import re
import shlex
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .launcher import run_prefix_tool
from .models import PREFIX_TYPES, FixRecipe, Runner
from .paths import Paths
from .prefixes import prefix_paths
from .settings import Settings
from .store import Store
from .utils import EWTError, expand, now_iso, read_json, run_command, slugify, write_json


DLL_NAMES = {
    "dsound.dll", "d3d8.dll", "d3d9.dll", "d3d10.dll", "d3d10core.dll",
    "d3d10_1.dll", "d3d11.dll", "dxgi.dll", "ddraw.dll", "opengl32.dll",
    "winplay.dll", "wined3d.dll", "libwine.dll", "glide.dll", "glide2x.dll",
    "glide3x.dll", "3dfxspl2.dll", "3dfxspl3.dll",
}
CONFIG_SUFFIXES = {".ini", ".conf"}
INSTALLER_SUFFIXES = {".exe", ".msi"}
README_NAMES = (
    "readme.txt", "read me.txt", "readme.md", "readme.html",
    "00readme2.txt", "readme_dsoal.txt", "notes.txt",
)


# -- storage ------------------------------------------------------------
def recipe_file(paths: Paths, fix_id: str) -> Path:
    return paths.recipes_dir / f"{slugify(fix_id)}.json"


def load_recipes(paths: Paths) -> list[FixRecipe]:
    recipes: list[FixRecipe] = []
    for file in sorted(paths.recipes_dir.glob("*.json")):
        data = read_json(file, None)
        if isinstance(data, dict):
            recipes.append(FixRecipe.from_dict(data))
    return recipes


def get_recipe(paths: Paths, fix_id: str) -> FixRecipe:
    recipe = read_json(recipe_file(paths, fix_id), None)
    if not isinstance(recipe, dict):
        raise EWTError(f"Unknown fix recipe {fix_id!r}")
    return FixRecipe.from_dict(recipe)


def save_recipe(paths: Paths, recipe: FixRecipe) -> None:
    write_json(recipe_file(paths, recipe.id), recipe.to_dict())


def open_recipe_in_editor(paths: Paths, fix_id: str) -> None:
    recipe = get_recipe(paths, fix_id)
    file = recipe_file(paths, recipe.id)
    import os
    import shlex

    editor = shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano")
    try:
        run_command([*editor, str(file)], capture=False)
    except EWTError:
        raise EWTError(f"Editor {editor!r} failed; edit {file} manually")


# -- generation ---------------------------------------------------------
def _is_risky(actions: list[dict[str, Any]], tags: list[str]) -> bool:
    return (
        any(action.get("type") in {"install", "batch"} for action in actions)
        or "driver" in tags
    )


def _recipe_is_risky(recipe: FixRecipe) -> bool:
    return _is_risky(recipe.actions, recipe.tags)


def _recipe_signature(recipe: FixRecipe) -> str:
    """Fingerprint the parts of a recipe that affect what applying it does."""
    return json.dumps({
        "source": recipe.source,
        "target": recipe.target,
        "actions": recipe.actions,
        "tags": recipe.tags,
    }, sort_keys=True)


def scan_fixes_dir(fixes_dir: str | Path, paths: Paths, force: bool = False) -> tuple[int, int]:
    """Generate recipes for every top-level folder in the fixes directory."""
    root = expand(fixes_dir)
    if not root.is_dir():
        raise EWTError(f"Fixes directory not found: {root}")
    created = 0
    updated = 0
    for folder in sorted(child for child in root.iterdir() if child.is_dir()):
        fix_id = slugify(folder.name)
        existing = recipe_file(paths, fix_id).is_file()
        if existing and not force:
            continue
        recipe = generate_recipe(folder)
        if existing:
            old = get_recipe(paths, fix_id)
            unchanged = _recipe_signature(old) == _recipe_signature(recipe)
            # Only carry user review state across when the applicable actions
            # did not change. A newly added installer/batch action must be
            # reviewed again before it can run.
            recipe.reviewed = old.reviewed and unchanged
            recipe.enabled = old.enabled if unchanged else recipe.enabled
            recipe.notes = old.notes
            recipe.origin = old.origin
            if not unchanged and _recipe_is_risky(recipe):
                warning = "Recipe changed and now contains risky actions; review before enabling."
                recipe.notes = "\n".join(filter(None, (recipe.notes, warning)))
        save_recipe(paths, recipe)
        if existing:
            updated += 1
        else:
            created += 1
    return created, updated


def generate_recipe(folder: Path) -> FixRecipe:
    fix_id = slugify(folder.name)
    files = [p for p in folder.rglob("*") if p.is_file()]

    def relative(path: Path) -> str:
        return str(path.relative_to(folder))

    actions: list[dict[str, Any]] = []
    notes: list[str] = []
    tags: list[str] = []

    dlls = [p for p in files if p.suffix.lower() == ".dll"]
    grouped_dlls, dll_notes = _group_dlls(dlls)
    notes.extend(dll_notes)
    for name, variants in grouped_dlls.items():
        target = "{game_dir}/" + variants[0][1].name
        if name not in DLL_NAMES:
            notes.append(f"Unrecognized DLL {variants[0][1].name}: verify the destination before applying.")
        for arch, dll in variants:
            action: dict[str, Any] = {
                "type": "copy",
                "source": relative(dll),
                "destination": target,
                "note": "Game-local DLL override",
            }
            if arch:
                action["arch"] = arch
            actions.append(action)
    if dlls:
        tags.append("dll")

    configs = [p for p in files if p.suffix.lower() in CONFIG_SUFFIXES]
    seen_configs: set[str] = set()
    for config in sorted(configs):
        if config.name.lower() in seen_configs:
            continue
        seen_configs.add(config.name.lower())
        actions.append({
            "type": "copy",
            "source": relative(config),
            "destination": "{game_dir}/" + config.name,
            "note": "Configuration file - edit if needed",
        })
    if configs:
        tags.append("config")

    regs = sorted(p for p in files if p.suffix.lower() == ".reg")
    for reg in regs:
        actions.append({"type": "reg", "file": relative(reg)})
    if regs:
        tags.append("registry")

    batches = sorted(p for p in files if p.suffix.lower() == ".bat")
    installers_bat = [p for p in batches if "install" in p.name.lower()]
    for bat in installers_bat:
        actions.append({
            "type": "batch",
            "file": relative(bat),
            "note": "Run the batch file inside the prefix; review it first.",
        })
    if installers_bat:
        tags.append("batch")
    if len(batches) > len(installers_bat):
        notes.append("Additional batch files found: " + ", ".join(
            relative(p) for p in batches if p not in installers_bat
        ))

    exes = [p for p in files if p.suffix.lower() in INSTALLER_SUFFIXES]
    installer_words = (
        "setup", "install", "redist", "xna", "flash", "vbaudio", "dotnet",
        "directx", "vcredist", "msi", "dxwebsetup",
    )
    installers = [
        p for p in exes
        if any(word in p.name.lower() for word in installer_words)
        or "installer" in folder.name.lower()
    ]
    for installer in sorted(installers, key=lambda p: p.name):
        actions.append({
            "type": "install",
            "file": relative(installer),
            "args": "",
            "note": "Windows installer - no automated uninstall is provided.",
        })
    if installers:
        tags.append("installer")
    if len(exes) > len(installers):
        notes.append("Other executables found: " + ", ".join(
            relative(p) for p in exes if p not in installers
        ))

    archives = [p for p in files if p.suffix.lower() in {".zip", ".rar", ".7z", ".tar", ".gz"}]
    if archives:
        notes.append("Archives included (extract manually): " + ", ".join(relative(p) for p in archives))
        tags.append("archive")
    drivers = [p for p in files if p.suffix.lower() in {".sys", ".inf", ".cat"}]
    if drivers:
        notes.append("Contains Windows driver files - not usable inside Wine.")
        tags.append("driver")
        if actions:
            notes.append("Driver recipes are disabled by default; review before enabling.")
    if any(p.suffix.lower() in {".sdb"} for p in files):
        notes.append("Contains an Application Compatibility database (.sdb); install via the included batch file.")
    if not actions:
        notes.append("No automatically applicable action detected. Use this recipe as a manual instruction.")

    kind = _classify(tags)
    description = _description(folder, notes)

    # Installers and batch files are disabled until the user reviews them.
    risky = _is_risky(actions, tags)
    return FixRecipe(
        id=fix_id,
        name=folder.name,
        source=str(folder),
        kind=kind,
        description=description,
        notes="\n".join(notes),
        enabled=bool(actions) and not risky,
        reviewed=False,
        target="game" if kind in {"dll", "config"} else "prefix",
        actions=actions,
        tags=tags,
        origin="generated",
    )


def _group_dlls(dlls: list[Path]) -> tuple[dict[str, list[tuple[str | None, Path]]], list[str]]:
    """Select one DLL per architecture instead of copying every variant over the same file."""
    grouped: dict[str, list[Path]] = {}
    for dll in dlls:
        grouped.setdefault(dll.name.lower(), []).append(dll)
    notes: list[str] = []
    result: dict[str, list[tuple[str | None, Path]]] = {}
    for name, candidates in grouped.items():
        if len(candidates) == 1:
            result[name] = [(None, candidates[0])]
            continue
        selected: dict[str, Path] = {}
        for dll in sorted(candidates):
            parts = {part.lower() for part in dll.parts}
            if parts & {"arm64", "aarch64"}:
                continue
            arch = None
            if parts & {"x86", "i386", "i686", "32bit", "32-bit"}:
                arch = "win32"
            elif parts & {"x64", "amd64", "x86_64", "64bit", "64-bit"}:
                arch = "win64"
            if arch and arch not in selected:
                selected[arch] = dll
        if not selected:
            selected["win64"] = candidates[0]
            notes.append(f"Multiple variants of {name} found with no architecture hint; using {candidates[0].name}.")
        result[name] = [(arch, path) for arch, path in sorted(selected.items(), reverse=True)]
    return result, notes


def _classify(tags: list[str]) -> str:
    if "dll" in tags:
        return "dll"
    if "registry" in tags:
        return "registry"
    if "installer" in tags:
        return "installer"
    if "batch" in tags:
        return "batch"
    if "config" in tags:
        return "config"
    return "manual"


def _description(folder: Path, notes: list[str]) -> str:
    for name in README_NAMES:
        candidate = folder / name
        if not candidate.is_file():
            continue
        try:
            lines = [
                line.strip() for line in candidate.read_text(encoding="utf-8", errors="replace").splitlines()
                if line.strip()
            ]
        except OSError:
            continue
        if lines:
            text = " ".join(lines[:3])
            return text[:300] + ("..." if len(text) > 300 else "")
    if notes:
        return notes[0][:300]
    return f"Fix collection from {folder.name}"


# -- applying / reverting ------------------------------------------------
def resolve_placeholders(value: str, fix: FixRecipe, game: dict[str, Any] | None, prefix: dict[str, Any] | None) -> str:
    replacements: dict[str, str] = {
        "{fix_dir}": str(expand(fix.source)),
        "{game_id}": str((game or {}).get("id", "")),
    }
    if game:
        replacements["{game_dir}"] = str(expand(game.get("workdir") or Path(game["exe"]).parent)) if game.get("exe") else str(expand(game.get("rom") or game.get("apk") or Path.home()))
        replacements["{exe_dir}"] = str(expand(Path(game["exe"]).parent)) if game.get("exe") else replacements["{game_dir}"]
    if prefix:
        paths = prefix_paths(prefix)
        for key, path in paths.items():
            replacements[f"{{{key}}}"] = str(path)
    result = value
    for key, item in replacements.items():
        result = result.replace(key, item)
    unresolved = re.search(r"\{[a-z_]+\}", result)
    if unresolved:
        raise EWTError(f"Unresolved fix placeholder {unresolved.group(0)} in {value!r}")
    return result


def _allowed_destination_roots(
    fix: FixRecipe,
    game: dict[str, Any] | None,
    prefix: dict[str, Any] | None,
) -> list[Path]:
    """Directories a fix is allowed to write to for its declared target."""
    candidates: list[Path] = []
    if fix.target == "game":
        if game and game.get("exe"):
            candidates.append(expand(game.get("workdir") or Path(game["exe"]).parent))
        elif game and game.get("rom"):
            candidates.append(expand(game["rom"]).parent)
        elif game and game.get("apk"):
            candidates.append(expand(game["apk"]).parent)
    elif fix.target == "prefix" and prefix:
        candidates.append(expand(prefix["path"]))
    return [candidate.resolve() for candidate in candidates]


def apply_fix(
    fix: FixRecipe,
    game: dict[str, Any] | None,
    prefix: dict[str, Any] | None,
    runner: Runner,
    settings: Settings,
    paths: Paths,
    store: Store,
    tools: dict[str, str],
    dry_run: bool = False,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    emit = log or (lambda msg: print(msg))
    if not fix.ready and not fix.enabled:
        raise EWTError(f"Fix {fix.id!r} is disabled; review it first (ewt fixes review {fix.id})")
    if fix.target == "game" and not game:
        raise EWTError(f"Fix {fix.id!r} needs a game target")
    if fix.target == "prefix" and not prefix:
        raise EWTError(f"Fix {fix.id!r} needs a prefix target")
    if runner.type not in PREFIX_TYPES:
        raise EWTError("Fixes require a Wine or Proton runner")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = paths.data / "backups" / f"{stamp}-{slugify(fix.id)}"
    record: dict[str, Any] = {
        "fix_id": fix.id,
        "fix_name": fix.name,
        "game_id": (game or {}).get("id"),
        "prefix_id": (prefix or {}).get("id"),
        "runner_id": runner.id,
        "applied_at": now_iso(),
        "backups": [],
        "created": [],
        "manual": [],
        "dry_run": dry_run,
    }

    if not dry_run:
        store.record_application(record)

    try:
        for action in fix.actions:
            action_type = action.get("type")
            if action_type == "note":
                emit(f"[note] {action.get('text', '')}")
                continue
            if action_type == "copy":
                action_arch = action.get("arch")
                if action_arch:
                    target_arch = str((prefix or {}).get("arch", "win64"))
                    if action_arch != target_arch:
                        emit(f"skipped {action['source']} (requires {action_arch}, target is {target_arch})")
                        continue
                source = expand(fix.source) / action["source"]
                if not source.is_file():
                    raise EWTError(f"Fix source missing: {source}")
                destination = Path(resolve_placeholders(action["destination"], fix, game, prefix)).resolve()
                allowed_roots = _allowed_destination_roots(fix, game, prefix)
                if not allowed_roots or not any(
                    destination != root and destination.is_relative_to(root) for root in allowed_roots
                ):
                    raise EWTError(f"Unsafe fix destination outside {fix.target}: {destination}")
                if dry_run:
                    emit(f"copy {source} -> {destination}")
                    continue
                backup_path = (backup_dir / destination.relative_to(destination.anchor)).resolve()
                if not backup_path.is_relative_to(backup_dir.resolve()):
                    raise EWTError(f"Unsafe fix backup path: {backup_path}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    backup_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destination, backup_path)
                    record["backups"].append({"original": str(destination), "backup": str(backup_path)})
                else:
                    record["created"].append(str(destination))
                shutil.copy2(source, destination)
                emit(f"copied {source.name} -> {destination}")
            elif action_type == "reg":
                reg_file = expand(fix.source) / action["file"]
                if not reg_file.is_file():
                    raise EWTError(f"Registry file missing: {reg_file}")
                if dry_run:
                    emit(f"import registry {reg_file}")
                    continue
                run_prefix_tool(runner, prefix, "regedit", ["/S", str(reg_file)], settings, tools, timeout=120)
                record["manual"].append(f"Registry imported from {reg_file} (no automatic uninstall)")
                emit(f"imported registry {reg_file}")
            elif action_type == "install":
                installer = expand(fix.source) / action["file"]
                if not installer.is_file():
                    raise EWTError(f"Installer missing: {installer}")
                args = shlex.split(action.get("args", ""))
                if dry_run:
                    emit(f"install {installer} {' '.join(args)}")
                    continue
                run_prefix_tool(runner, prefix, str(installer), args, settings, tools, timeout=900)
                record["manual"].append(f"Ran installer {installer.name} (no automatic uninstall)")
                emit(f"ran installer {installer.name}")
            elif action_type == "batch":
                batch = expand(fix.source) / action["file"]
                if not batch.is_file():
                    raise EWTError(f"Batch file missing: {batch}")
                if dry_run:
                    emit(f"batch {batch}")
                    continue
                run_prefix_tool(runner, prefix, "cmd", ["/C", str(batch)], settings, tools, timeout=900)
                record["manual"].append(f"Ran batch {batch.name} (no automatic uninstall)")
                emit(f"ran batch {batch.name}")
            else:
                raise EWTError(f"Unknown fix action type: {action_type}")
    except Exception:
        if not dry_run:
            record["incomplete"] = True
            store.save()
        raise

    if not dry_run:
        record["complete"] = True
        store.save()
    return record


def revert_fix(index: int, store: Store, log: Callable[[str], None] | None = None) -> None:
    emit = log or (lambda msg: print(msg))
    record = store.applications()[index]
    if record.get("backups"):
        for item in record["backups"]:
            original = Path(item["original"])
            backup = Path(item["backup"])
            if backup.is_file():
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup, original)
                emit(f"restored {original}")
    for created in record.get("created", []):
        path = Path(created)
        if path.is_file():
            path.unlink()
            emit(f"removed {path}")
    store.remove_application(index)
    for manual in record.get("manual", []):
        emit(f"manual cleanup required: {manual}")
