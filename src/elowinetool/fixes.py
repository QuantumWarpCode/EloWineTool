"""Fix recipe generation, storage and application."""

from __future__ import annotations

import json
import re
import shlex
import shutil
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .fix_catalog import BuiltinFix, FIX_BY_FOLDER, SUPPORTED_FIX_IDS
from .launcher import run_prefix_tool
from .models import PREFIX_TYPES, FixRecipe, Runner
from .paths import Paths
from .prefixes import prefix_paths
from .settings import Settings
from .store import Store
from .utils import EWTError, expand, now_iso, read_json, run_command, slugify, write_json


MANAGED_ORIGINS = frozenset({"builtin", "generated"})


# -- storage ------------------------------------------------------------
def recipe_file(paths: Paths, fix_id: str) -> Path:
    return paths.recipes_dir / f"{slugify(fix_id)}.json"


def load_recipes(paths: Paths) -> list[FixRecipe]:
    recipes: list[FixRecipe] = []
    for file in sorted(paths.recipes_dir.glob("*.json")):
        data = read_json(file, None)
        if isinstance(data, dict) and _recipe_supported(data, file.stem):
            recipes.append(FixRecipe.from_dict(data))
    return recipes


def get_recipe(paths: Paths, fix_id: str) -> FixRecipe:
    recipe = read_json(recipe_file(paths, fix_id), None)
    if not isinstance(recipe, dict) or not _recipe_supported(recipe, fix_id):
        raise EWTError(f"Unknown or unsupported fix recipe {fix_id!r}")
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
def _recipe_supported(data: dict[str, Any], fallback_id: str = "") -> bool:
    """Hide unsupported generated recipes while preserving user-authored ones."""
    origin = data.get("origin", "generated")
    if origin not in MANAGED_ORIGINS:
        return True
    fix_id = str(data.get("id") or fallback_id or "")
    return fix_id in SUPPORTED_FIX_IDS


def _recipe_is_risky(recipe: FixRecipe) -> bool:
    return (
        any(action.get("type") in {"install", "batch"} for action in recipe.actions)
        or "driver" in recipe.tags
    )


def _recipe_signature(recipe: FixRecipe) -> str:
    """Fingerprint the parts of a recipe that affect what applying it does."""
    return json.dumps({
        "source": recipe.source,
        "target": recipe.target,
        "actions": recipe.actions,
        "tags": recipe.tags,
    }, sort_keys=True)


def builtin_recipe(spec: BuiltinFix, folder: Path) -> FixRecipe:
    """Create a recipe from a curated definition and its external source folder."""
    return FixRecipe(
        id=spec.id,
        name=spec.name,
        source=str(folder),
        kind=spec.kind,
        description=spec.description,
        notes=spec.notes,
        enabled=spec.enabled,
        reviewed=False,
        target=spec.target,
        actions=[deepcopy(action) for action in spec.actions],
        tags=list(spec.tags),
        origin="builtin",
    )


def generate_recipe(folder: Path) -> FixRecipe:
    """Build the curated recipe for a supported folder name."""
    spec = FIX_BY_FOLDER.get(folder.name)
    if not spec:
        raise EWTError(f"Unsupported fix folder {folder.name!r}")
    return builtin_recipe(spec, folder)


def scan_fixes_dir(fixes_dir: str | Path, paths: Paths, force: bool = False) -> tuple[int, int]:
    """Refresh recipes only for curated fixes found in the fixes directory."""
    root = expand(fixes_dir)
    if not root.is_dir():
        raise EWTError(f"Fixes directory not found: {root}")
    created = 0
    updated = 0
    for folder in sorted(child for child in root.iterdir() if child.is_dir()):
        spec = FIX_BY_FOLDER.get(folder.name)
        if not spec:
            continue
        file = recipe_file(paths, spec.id)
        existing = read_json(file, None) if file.is_file() else None
        recipe = builtin_recipe(spec, folder)
        if isinstance(existing, dict):
            old = FixRecipe.from_dict(existing)
            if old.origin not in MANAGED_ORIGINS:
                continue
            unchanged = _recipe_signature(old) == _recipe_signature(recipe)
            if unchanged and not force:
                recipe.reviewed = old.reviewed
                recipe.enabled = old.enabled
                recipe.notes = old.notes
            else:
                if not unchanged and _recipe_is_risky(recipe):
                    warning = "Recipe changed and now contains risky actions; review before enabling."
                    recipe.notes = "\n".join(filter(None, (recipe.notes, warning)))
                recipe.enabled = spec.enabled
                recipe.reviewed = False
            save_recipe(paths, recipe)
            updated += 1
        else:
            save_recipe(paths, recipe)
            created += 1
    return created, updated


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
