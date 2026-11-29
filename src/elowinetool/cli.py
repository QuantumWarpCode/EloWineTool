"""Command-line interface for EloWineTool."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .catalog import filter_runners
from .discovery import Discovery
from .fixes import (
    apply_fix,
    get_recipe,
    load_recipes,
    open_recipe_in_editor,
    recipe_file,
    revert_fix,
    save_recipe,
    scan_fixes_dir,
)
from .config_bridge import backup_if_exists, preview_changes
from .config_profiles import (
    create_profile,
    export_profile,
    import_preview,
    import_profile,
    read_profile,
)
from .dependency_suggestions import describe_suggestions, suggest
from .desktop_entries import (
    WRITE_ACTIONS,
    apply_plan as apply_desktop_entry_plan,
    build_plan as build_desktop_entry_plan,
    describe_plan as describe_desktop_entry_plan,
    launcher_command as desktop_launcher_command,
    write_entry as write_desktop_entry,
)
from .drive_manager import (
    apply_change as apply_drive_change,
    describe_change as describe_drive_change,
    describe_drives,
    list_drives,
    propose_add as propose_drive_add,
    propose_remove as propose_drive_remove,
)
from .game_fields import parse_game_edits
from .games import (
    ensure_game_prefix,
    import_apks,
    import_roms,
    import_steam,
    is_game_installed,
    make_game,
    pick_runner,
    scan_for_games,
)
from .installer_metadata import (
    game_record_from_view,
    inspect_script,
    summarize_install_scripts,
)
from .known_configs import (
    apply_known_config,
    apply_preview,
    build_changes,
    describe_import,
    describe_resolved,
    describe_known_config,
    import_known_config,
    read_known_config,
    resolve_targets,
)
from .launcher import build_game_command, describe_controller_handoff, launch, run_prefix_tool
from .launcher_config import describe_view, views as launcher_config_views
from .launchers import LAUNCHERS, detect_launchers, import_launchers, launch_launcher
from .steam_dependencies import discover as discover_steam_dependencies
from .lutris_config import (
    apply_config as apply_lutris_config,
    describe as describe_lutris_config,
    find_config as find_lutris_config,
    list_configs as lutris_configs,
    parse_edits as parse_lutris_edits,
    propose_change as propose_lutris_change,
)
from .minecraft import detect_minecraft, import_minecraft
from .models import PREFIX_TYPES, RUNNER_TYPES, STEAM_TOOL_TYPES, Runner
from .paths import Paths
from .runner_availability import check_installed, describe_availability
from .performance_profiles import (
    SYNC_MODES,
    apply_profile as apply_performance_profile,
    remove_profile as remove_performance_profile,
    save_profile as save_performance_profile,
)
from .prefix_backup import (
    describe_export,
    describe_restore,
    export_prefix,
    read_archive,
    restore_prefix,
)
from .prefix_fields import parse_prefix_edits, prefix_config, prefix_config_values
from .prefix_health import collect_health, describe_health
from .prefix_run import create_shortcut, describe_run, run_exe
from .prefix_templates import (
    apply_template,
    clone_prefix,
    describe_template_apply,
    template_from_prefix,
    template_verbs,
)
from .prefixes import create_prefix, delete_prefix
from .program_inventory import describe_programs, program_game, scan_programs
from .protontricks import (
    apply_verbs as apply_protontricks_verbs,
    describe_launch as describe_protontricks_launch,
    describe_verbs as describe_protontricks_verbs,
)
from .settings import Settings
from .steam_config import apply_options as apply_steam_options, propose_changes as propose_steam_changes
from .steam_owned import (
    API_KEY_URL,
    DEFAULT_TIMEOUT,
    apply_owned_plan,
    build_owned_plan,
    detect_steam_id,
    fetch_owned_games,
    format_owned_plan,
)
from .store import Store
from .winetricks import apply_verbs, describe_apply, list_verbs, normalize_verbs, save_verb_set
from .utils import (
    EWTError,
    expand,
    format_table,
    is_library_game,
    now_iso,
    slugify,
    steam_is_running,
    steam_launch_options,
)


class Context:
    def __init__(self, as_json: bool = False):
        self.paths = Paths.discover()
        self.paths.ensure()
        self.settings = Settings(self.paths)
        self.store = Store(self.paths)
        self.discovery = Discovery(self.settings, self.paths)
        self._runners: list[Runner] | None = None
        self._tools: dict[str, str] | None = None
        self.as_json = as_json

    @property
    def runners(self) -> list[Runner]:
        if self._runners is None:
            self._runners = self.discovery.runners()
        return self._runners

    @property
    def tools(self) -> dict[str, str]:
        if self._tools is None:
            self._tools = self.discovery.tools()
        return self._tools

    def runner(
        self,
        runner_id: str | None = None,
        game: dict[str, Any] | None = None,
        prefix: dict[str, Any] | None = None,
        allow_uninstalled: bool = False,
    ) -> Runner:
        wanted = runner_id
        if not wanted and game:
            wanted = game.get("runner_id")
        if not wanted and prefix:
            wanted = prefix.get("runner_id")
        if not wanted:
            wanted = pick_runner(self.runners, self.settings)
        runner = next((r for r in self.runners if r.id == wanted), None)
        if not runner:
            raise EWTError(f"Unknown runner {wanted!r} (run 'ewt runners list')")
        if not runner.installed and not allow_uninstalled:
            raise EWTError(f"Runner {runner.name} {runner.version} is not installed")
        return runner

    def emit(self, data: Any, text: Callable[[], str] | str) -> None:
        if self.as_json:
            print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        else:
            print(text() if callable(text) else text)


def _game_by_id(ctx: Context, game_id: str) -> dict[str, Any]:
    game = ctx.store.resolve_game(game_id)
    if not game:
        raise EWTError(f"Unknown game {game_id!r}")
    return game


def _prefix_by_id(ctx: Context, prefix_id: str) -> dict[str, Any]:
    prefix = ctx.store.resolve_prefix(prefix_id)
    if not prefix:
        raise EWTError(f"Unknown prefix {prefix_id!r}")
    return prefix


def confirm_changes(args: argparse.Namespace, preview: str) -> bool:
    """Show a config diff and require a clear yes before writing it."""
    if not preview:
        raise EWTError("No configuration changes to preview")
    print(preview, file=sys.stderr)
    if getattr(args, "yes", False):
        return True
    if not sys.stdin.isatty():
        raise EWTError("Confirmation required; re-run with --yes after reviewing the preview")
    return input("Apply these changes? [y/N] ").strip().lower() in {"y", "yes"}


# -- runners -------------------------------------------------------------
def cmd_runners(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        runners = ctx.runners
        if args.type:
            runners = [r for r in runners if r.type == args.type]
        runners = filter_runners(
            runners,
            installed_only=getattr(args, "installed_only", False),
            recommended_only=getattr(args, "recommended_only", False),
        )
        if args.uninstalled:
            runners = [r for r in runners if not r.installed]
        ctx.emit(
            [r.to_dict() for r in runners],
            lambda: format_table(
                ["ID", "TYPE", "NAME", "VERSION", "STATUS", "ENABLED", "PATH"],
                [
                    (r.id, r.type_label, r.name, r.version, r.status_label,
                     "yes" if r.enabled else "no", r.binary)
                    for r in runners
                ],
            ),
        )
    elif action == "refresh":
        runners = ctx.discovery.scan()
        installed = sum(1 for r in runners if r.installed)
        uninstalled = len(runners) - installed
        ctx.emit(
            {
                "scanned_at": now_iso(),
                "installed": installed,
                "uninstalled": uninstalled,
                "count": len(runners),
            },
            f"Discovered {installed} installed runners; {uninstalled} catalog versions are uninstalled.",
        )
    elif action == "info":
        runner = ctx.runner(args.id, allow_uninstalled=True)
        game_count = sum(1 for g in ctx.store.games().values() if g.get("runner_id") == runner.id)
        data = dict(runner.to_dict(), games_using=game_count)
        ctx.emit(data, lambda: "\n".join(
            f"{key}: {value}" for key, value in data.items()
            if key not in {"cores"} or value
        ))
        if runner.cores and not ctx.as_json:
            print("Cores:")
            print(format_table(["ID", "NAME", "SYSTEM"], [(c["id"], c["name"], c["system"]) for c in runner.cores]))
    elif action in {"enable", "disable"}:
        runner = ctx.runner(args.id, allow_uninstalled=True)
        if not runner.installed:
            raise EWTError(f"Cannot {action} {runner.name} {runner.version}: it is not installed")
        disabled = set(ctx.settings.get("disabled_runners", []) or [])
        if action == "enable":
            disabled.discard(runner.id)
        else:
            disabled.add(runner.id)
        ctx.settings.set("disabled_runners", sorted(disabled))
        ctx.settings.save()
        if ctx._runners is not None:
            for item in ctx._runners:
                if item.id == runner.id:
                    item.enabled = action == "enable"
        ctx.emit({"id": runner.id, "enabled": action == "enable"}, f"{runner.name} {action}d.")
    elif action == "tools":
        tools = ctx.tools
        ctx.emit(tools, lambda: format_table(["TOOL", "PATH"], sorted(tools.items())))
    elif action == "available":
        report, comparisons = check_installed(
            ctx.discovery.collect_installed(),
            offline=args.offline,
            timeout=args.timeout,
        )
        if args.type:
            comparisons = [item for item in comparisons if item.runner_type == args.type]
        ctx.emit(
            {
                "report": report.to_dict(),
                "comparisons": [item.to_dict() for item in comparisons],
                "read_only": True,
            },
            lambda: describe_availability(report, comparisons),
        )


# -- prefixes ------------------------------------------------------------
def cmd_prefixes(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        prefixes = list(ctx.store.prefixes().values())
        runner_names = {runner.id: runner.name for runner in ctx.runners}
        ctx.emit(
            prefixes,
            lambda: format_table(
                ["ID", "NAME", "ARCH", "RUNNER", "PATH"],
                [
                    (
                        p["id"], p["name"], p.get("arch", ""),
                        runner_names.get(p.get("runner_id")) or p.get("runner_id") or "-",
                        p["path"],
                    )
                    for p in prefixes
                ],
            ),
        )
    elif action == "create":
        prefix = create_prefix(
            args.name, ctx.store, ctx.settings, ctx.paths, ctx.runners,
            runner_id=args.runner, arch=args.arch, path=args.path,
        )
        ctx.emit(prefix, f"Created prefix {prefix['name']} at {prefix['path']}")
    elif action == "delete":
        prefix = _prefix_by_id(ctx, args.id)
        delete_prefix(
            prefix["id"], ctx.store,
            remove_files=not args.keep_files, force=args.force,
        )
        ctx.emit({"deleted": prefix["id"]}, f"Deleted prefix {prefix['name']}")
    elif action == "config":
        prefix = _prefix_by_id(ctx, args.id)
        if not args.values:
            values = prefix_config_values(prefix)
            ctx.emit(values, lambda: "\n".join(f"{key}: {value}" for key, value in values.items()))
            return
        config = prefix_config(prefix)
        config.update(parse_prefix_edits(args.values))
        record = ctx.store.update_prefix(prefix["id"], {"config": config})
        ctx.emit(record["config"], f"Updated config for prefix {prefix['name']}")
    elif action == "info":
        prefix = _prefix_by_id(ctx, args.id)
        games = [g["name"] for g in ctx.store.games().values() if g.get("prefix_id") == prefix["id"]]
        from .prefixes import prefix_paths

        data = dict(prefix, paths={k: str(v) for k, v in prefix_paths(prefix).items()}, games=games)
        ctx.emit(data, lambda: _prefix_info_text(prefix, games))
    elif action == "health":
        prefix = _prefix_by_id(ctx, args.id)
        report = collect_health(prefix, ctx.runners, ctx.paths.desktop_dir)
        ctx.emit(report, lambda: describe_health(report))
    elif action == "run":
        prefix = _prefix_by_id(ctx, args.id)
        runner = ctx.runner(args.runner, prefix=prefix)
        if args.dry_run:
            preview = describe_run(args.exe, args.args or "", runner, prefix, ctx.settings, ctx.tools)
            ctx.emit(
                {"command": preview, "prefix": prefix["path"], "exe": args.exe}, preview,
            )
            return
        proc = run_exe(
            args.exe, args.args or "", runner, prefix, ctx.settings, ctx.paths, ctx.tools,
            wait=not args.no_wait,
            log_callback=(lambda _: None) if ctx.as_json else None,
        )
        ctx.emit(
            {
                "exe": args.exe, "prefix": prefix["path"],
                "pid": getattr(proc, "pid", None),
                "returncode": getattr(proc, "returncode", None),
            },
            f"Ran {args.exe} in prefix {prefix['name']}" if proc else "Dry run complete",
        )
    elif action == "shortcut":
        prefix = _prefix_by_id(ctx, args.id)
        runner = next(
            (r for r in ctx.runners if r.id == (args.runner or prefix.get("runner_id"))), None,
        )
        path = create_shortcut(
            args.name or "", args.exe, args.args or "", prefix,
            runner.id if runner else None, ctx.paths,
        )
        ctx.emit({"path": str(path)}, f"Created prefix shortcut: {path}")
    elif action in {"winecfg", "regedit", "repair", "winetricks"}:
        prefix = _prefix_by_id(ctx, args.id)
        if action == "winetricks":
            verbs = normalize_verbs(args.verbs or [])
            if args.dry_run:
                tool = args.tool or ctx.tools.get("winetricks") or "winetricks"
                preview = describe_apply(prefix, verbs, tool)
                ctx.emit({"command": preview, "prefix": prefix["path"]}, preview)
                return
            runner = ctx.runner(args.runner, prefix=prefix)
            proc = apply_verbs(runner, prefix, verbs, ctx.settings, ctx.tools)
        else:
            runner = ctx.runner(args.runner, prefix=prefix)
            if action == "winecfg":
                tool, extra = "winecfg", []
            elif action == "regedit":
                tool, extra = "regedit", []
            else:
                tool, extra = "wineboot", ["-u"]
            proc = run_prefix_tool(runner, prefix, tool, extra, ctx.settings, ctx.tools)
        output = (proc.stdout or "") + (proc.stderr or "")
        ctx.emit({"returncode": proc.returncode, "output": output}, output.strip() or f"{action} completed (status {proc.returncode})")


def _prefix_info_text(prefix: dict[str, Any], games: list[str]) -> str:
    from .prefixes import prefix_paths

    lines = [f"{key}: {value}" for key, value in prefix.items()]
    lines.append("paths:")
    lines.extend(f"  {key}: {value}" for key, value in prefix_paths(prefix).items())
    lines.append("games: " + (", ".join(games) or "(none)"))
    return "\n".join(lines)


# -- fixes ---------------------------------------------------------------
def cmd_fixes(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    recipes = load_recipes(ctx.paths)
    if action == "scan":
        created, updated = scan_fixes_dir(ctx.settings.get("fixes_dir"), ctx.paths, force=args.force)
        ctx.emit({"created": created, "updated": updated}, f"Scanned fixes: {created} new, {updated} updated.")
    elif action == "list":
        ctx.emit([r.to_dict() for r in recipes], lambda: format_table(
            ["ID", "NAME", "KIND", "TARGET", "READY", "REVIEWED"],
            [(r.id, r.name, r.kind, r.target, "yes" if r.ready else "no", "yes" if r.reviewed else "no") for r in recipes],
        ))
    elif action == "info":
        recipe = get_recipe(ctx.paths, args.id)
        applied = [a for a in ctx.store.applications() if a.get("fix_id") == recipe.id]
        data = dict(recipe.to_dict(), applications=len(applied))
        ctx.emit(data, lambda: "\n".join([
            f"Name: {recipe.name} [{recipe.id}]",
            f"Kind: {recipe.kind}  Target: {recipe.target}  Ready: {recipe.ready}  Reviewed: {recipe.reviewed}",
            f"Source: {recipe.source}",
            f"Description: {recipe.description}",
            f"Notes: {recipe.notes or '(none)'}",
            "Actions:",
            *[f"  {i + 1}. {a.get('type')}: {a.get('source') or a.get('file') or a.get('text', '')}" + (f" -> {a['destination']}" if a.get("destination") else "") for i, a in enumerate(recipe.actions)],
            f"Applied {len(applied)} time(s)",
        ]))
    elif action == "edit":
        open_recipe_in_editor(ctx.paths, args.id)
        path = recipe_file(ctx.paths, args.id)
        ctx.emit({"path": str(path)}, f"Edited recipe: {path}")
    elif action == "review":
        recipe = get_recipe(ctx.paths, args.id)
        recipe.reviewed = True
        recipe.enabled = True
        save_recipe(ctx.paths, recipe)
        ctx.emit({"id": recipe.id, "reviewed": True, "enabled": True}, f"Marked {recipe.name} as reviewed and enabled.")
    elif action == "apply":
        recipe = get_recipe(ctx.paths, args.id)
        game = _game_by_id(ctx, args.game) if args.game else None
        prefix = _prefix_by_id(ctx, args.prefix) if args.prefix else None
        if game and not prefix and recipe.target != "game":
            prefix = ensure_game_prefix(game, ctx.store, ctx.settings, ctx.runners)
        if not game and recipe.target == "game":
            raise EWTError("This fix needs --game")
        if not prefix and recipe.target == "prefix":
            raise EWTError("This fix needs --prefix (or --game with a prefix)")
        runner = ctx.runner(args.runner, game=game, prefix=prefix)
        record = apply_fix(
            recipe, game, prefix, runner, ctx.settings, ctx.paths, ctx.store, ctx.tools,
            dry_run=args.dry_run,
            log=(lambda _: None) if ctx.as_json else None,
        )
        ctx.emit(record, f"Applied {recipe.name}" + (" (dry run)" if args.dry_run else ""))
    elif action == "revert":
        applications = ctx.store.applications()
        if not applications:
            raise EWTError("No applied fixes to revert")
        index = args.index if args.index is not None else len(applications) - 1
        if not 0 <= index < len(applications):
            raise EWTError(f"Application index {index} out of range")
        revert_fix(index, ctx.store, log=(lambda _: None) if ctx.as_json else None)
        ctx.emit({"reverted": index}, f"Reverted application #{index}")
    elif action == "applied":
        ctx.emit(ctx.store.applications(), lambda: format_table(
            ["#", "FIX", "GAME/PREFIX", "APPLIED AT"],
            [(i, a.get("fix_name"), a.get("game_id") or a.get("prefix_id") or "-", a.get("applied_at")) for i, a in enumerate(ctx.store.applications())],
        ))
    elif action == "source":
        path = str(expand(ctx.settings.get("fixes_dir")))
        if shutil.which("xdg-open"):
            import subprocess

            subprocess.Popen(["xdg-open", path])
        ctx.emit({"path": path}, path)
    elif action == "suggest":
        report = suggest(ctx.store, ctx.paths, args.prefix, args.game)
        ctx.emit(report, lambda: describe_suggestions(report))


# -- programs / drives / backups -----------------------------------------
def cmd_programs(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    prefix = _prefix_by_id(ctx, args.id)
    programs = scan_programs(prefix)
    if action == "scan":
        ctx.emit(programs, lambda: describe_programs(programs))
        return
    program = next((item for item in programs if item["id"] == args.program_id), None)
    if not program:
        raise EWTError(f"Unknown program {args.program_id!r} in this prefix")
    if action == "add":
        game = program_game(program, prefix, args.runner)
        if ctx.store.resolve_game(game["id"]):
            raise EWTError(f"A game named {game['name']!r} already exists")
        if args.dry_run:
            ctx.emit(game, f"Would add game: {game['name']} ({game['exe']})")
            return
        if not confirm_changes(args, f"Add game {game['name']} using {game['exe']}?"):
            return
        game_id = ctx.store.add_game(game)
        ctx.emit(dict(game, id=game_id), f"Added game {game['name']}")
        return
    if action == "shortcut":
        runner = next((r for r in ctx.runners if r.id == (args.runner or prefix.get("runner_id"))), None)
        from .prefix_run import create_shortcut

        candidates = program.get("exe_candidates") or []
        if not candidates:
            raise EWTError("Program has no executable to shortcut")
        if args.dry_run:
            ctx.emit({"exe": candidates[0]}, f"Would create shortcut for {program['name']}")
            return
        if not confirm_changes(args, f"Create shortcut for {program['name']}?"):
            return
        path = create_shortcut(
            program["name"], candidates[0], "", prefix,
            runner.id if runner else None, ctx.paths,
        )
        ctx.emit({"path": str(path)}, f"Created shortcut: {path}")


def cmd_drives(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    prefix = _prefix_by_id(ctx, args.id)
    if action == "list":
        drives = list_drives(prefix)
        ctx.emit(drives, lambda: describe_drives(drives))
        return
    proposal = (
        propose_drive_add(prefix, args.letter, args.target)
        if action == "add" else propose_drive_remove(prefix, args.letter)
    )
    if args.dry_run:
        preview = describe_drive_change(proposal)
        ctx.emit(proposal, preview)
        return
    if not confirm_changes(args, describe_drive_change(proposal)):
        return
    result = apply_drive_change(proposal)
    ctx.emit(result, f"Updated drive {proposal['letter']}: mapping")


def cmd_backup(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "export":
        prefix = _prefix_by_id(ctx, args.id)
        target = Path(args.target)
        if args.dry_run:
            preview = describe_export(prefix, target, args.files)
            ctx.emit({"target": str(target), "include_files": args.files}, preview)
            return
        if not confirm_changes(args, describe_export(prefix, target, args.files)):
            return
        result = export_prefix(prefix, target, include_files=args.files)
        ctx.emit(result, f"Exported prefix backup to {result['path']}")
        return
    info = read_archive(Path(args.archive))
    target = _prefix_by_id(ctx, args.prefix) if args.prefix else None
    if not target:
        target = ctx.store.get_prefix(str(info["marker"].get("prefix_id") or ""))
    if not target:
        raise EWTError("Backup targets an unknown prefix; pass --prefix")
    if args.dry_run:
        preview = describe_restore(info, target)
        ctx.emit({"prefix": target["id"], "files": len(info["files"])}, preview)
        return
    if not confirm_changes(args, describe_restore(info, target)):
        return
    result = restore_prefix(info, target, ctx.store)
    ctx.emit(result, f"Restored prefix {target['name']} from {Path(args.archive).name}")


def cmd_profiles(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        ctx.emit(
            ctx.settings.get("performance_profiles", {}),
            lambda: "\n".join(
                f"{key}: {value.get('name')}" for key, value in
                ctx.settings.get("performance_profiles", {}).items()
            ),
        )
        return
    if action == "save":
        values = {
            "dxvk_hud": args.dxvk_hud or "", "mangohud": args.mangohud,
            "vkbasalt": args.vkbasalt, "fsr": args.fsr,
            "frame_cap": args.frame_cap or "", "sync_mode": args.sync_mode,
        }
        record = save_performance_profile(ctx.settings, args.name, values)
        ctx.settings.save()
        ctx.emit(record, f"Saved performance profile {record['name']}")
        return
    if action == "remove":
        remove_performance_profile(ctx.settings, args.id)
        ctx.settings.save()
        ctx.emit({"removed": args.id}, f"Removed performance profile {args.id}")
        return
    if action == "apply":
        def confirm(preview: str) -> bool:
            return confirm_changes(args, preview)

        result = apply_performance_profile(
            ctx.settings, args.id, ctx.store, args.game, args.prefix,
            confirm=confirm,
        )
        ctx.emit(result, f"Applied performance profile {args.id}")
        return
    if action == "dry-run":
        profile = ctx.settings.get("performance_profiles", {}).get(args.id)
        if not profile:
            raise EWTError(f"Unknown performance profile {args.id!r}")
        game = _game_by_id(ctx, args.game) if args.game else None
        prefix = _prefix_by_id(ctx, args.prefix) if args.prefix else None
        from .performance_profiles import describe_apply

        preview = describe_apply(profile, args.game or args.prefix or "global", game, prefix)
        ctx.emit({"preview": preview}, preview)
        return
    if action == "export":
        if args.dry_run:
            ctx.emit({"target": args.target}, f"Would export config profile to {args.target}")
            return
        if not confirm_changes(args, f"Export portable config profile to {args.target}?"):
            return
        profile = create_profile(ctx.store, ctx.settings)
        result = export_profile(profile, Path(args.target), source_prefix=Path(ctx.settings.get("prefixes_dir")))
        ctx.emit({"path": str(result)}, f"Exported config profile to {result}")
        return
    if action == "import":
        profile = read_profile(Path(args.source))
        if args.dry_run:
            preview = import_preview(profile, ctx.store)
            ctx.emit({"preview": preview}, preview)
            return
        if not confirm_changes(args, import_preview(profile, ctx.store)):
            return
        result = import_profile(profile, ctx.store, ctx.paths)
        ctx.emit(result, f"Imported config profile from {args.source}")


def cmd_known_configs(args: argparse.Namespace, ctx: Context) -> None:
    """Import path-free known configs and apply them to local launcher configs."""
    action = args.action
    records = ctx.store.known_configs()
    if action == "list":
        ctx.emit(
            records,
            lambda: "\n".join(
                f"{key}: {value.get('name')}" for key, value in records.items()
            ) or "No known configs imported",
        )
        return
    if action == "import":
        config = read_known_config(Path(args.source))
        preview = describe_import(config, ctx.store)
        if args.dry_run:
            ctx.emit({"preview": preview}, preview)
            return
        if not confirm_changes(args, preview):
            return
        result = import_known_config(config, ctx.store, ctx.paths)
        ctx.emit(result, f"Imported known config {result['id']}")
        return

    config = ctx.store.get_known_config(args.id)
    if not config:
        raise EWTError(f"Unknown known config {args.id!r}")
    if action == "info":
        entries = resolve_targets(config)
        matches = [describe_resolved(entry, config) for entry in entries]
        preview = apply_preview(config, build_changes(config, entries))
        ctx.emit(
            {"config": config, "matches": matches, "preview": preview},
            lambda: "\n".join([describe_known_config(config), f"matches: {len(matches)}", "", preview]),
        )
        return
    if action == "remove":
        preview = f"Remove imported known config {args.id}?\n{describe_known_config(config)}"
        if args.dry_run:
            ctx.emit({"preview": preview}, preview)
            return
        if not confirm_changes(args, preview):
            return
        backup = backup_if_exists(ctx.paths.state_file)
        ctx.store.remove_known_config(args.id)
        detail = f"state backup: {backup.name}" if backup else "no prior state file to back up"
        ctx.emit(
            {"removed": args.id, "backup": str(backup) if backup else None},
            f"Removed known config {args.id}; {detail}",
        )
        return

    entries = resolve_targets(config)
    changes = build_changes(config, entries)
    matches = [describe_resolved(entry, config) for entry in entries]
    preview = apply_preview(config, changes)
    if args.dry_run:
        ctx.emit(
            {"config_id": config["id"], "matches": matches, "preview": preview},
            preview,
        )
        return
    if not any(change.changed for change in changes):
        ctx.emit(
            {"config_id": config["id"], "matches": matches, "changed": False},
            "No known config changes to apply",
        )
        return
    if config.get("launcher") == "steam" and steam_is_running():
        raise EWTError("Steam is running; fully exit Steam before applying Steam known configs")
    if not confirm_changes(args, preview):
        return
    report = apply_known_config(config, changes, confirm=lambda _: True)
    ctx.emit(
        {
            "config_id": config["id"],
            "matches": matches,
            "backups": [str(path) for path in report.backups],
            "updated": [str(path) for path in report.updated],
        },
        f"Applied known config {config['id']} to {len(report.updated)} local config(s)",
    )


# -- games ---------------------------------------------------------------
def cmd_games(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        games = [
            game for game in ctx.store.games().values()
            if is_library_game(game)
        ]
        if getattr(args, "installed_only", False):
            games = [game for game in games if is_game_installed(game)]
        ctx.emit(games, lambda: format_table(
            ["ID", "NAME", "RUNNER", "PREFIX", "SOURCE", "EXECUTABLE"],
            [(g["id"], g["name"], g.get("runner_id") or "-", g.get("prefix_id") or "-", g.get("source", ""), g.get("exe") or g.get("rom") or g.get("apk") or "-") for g in games],
        ))
    elif action == "add":
        chosen = ctx.runner(args.runner) if args.runner else None
        game = make_game(
            args.name,
            runner_id=chosen.id if chosen else pick_runner(ctx.runners, ctx.settings),
            exe=args.exe,
            rom=args.rom,
            apk=args.apk,
            steam_appid=args.steam_appid,
            args=args.game_args or "",
            workdir=args.workdir or "",
            notes=args.notes or "",
            core_id=args.core,
            use_protontricks=args.protontricks,
        )
        appid_runners = {"steam", *STEAM_TOOL_TYPES}
        if not any((game["exe"], game["rom"], game["apk"])):
            if not (chosen and chosen.type in appid_runners and args.steam_appid):
                raise EWTError(
                    "Provide --exe, --rom, --apk, or --steam-appid with a Steam/Steam-tool runner"
                )
        game_id = ctx.store.add_game(game)
        ctx.emit({"id": game_id}, f"Added game {game['name']} as {game_id}")
    elif action == "edit":
        game = _game_by_id(ctx, args.id)
        changes = parse_game_edits(args.values)
        ctx.store.update_game(game["id"], changes)
        ctx.emit(ctx.store.get_game(game["id"]), f"Updated {game['name']}")
    elif action == "remove":
        game = _game_by_id(ctx, args.id)
        ctx.store.remove_game(game["id"])
        ctx.emit({"removed": game["id"]}, f"Removed {game['name']}")
    elif action == "scan":
        count = scan_for_games(args.directory, ctx.store, ctx.settings, ctx.runners)
        ctx.emit({"added": count}, f"Added {count} game(s) from {args.directory}")
    elif action == "import-steam":
        created, updated = import_steam(ctx.store, ctx.settings, ctx.runners)
        ctx.emit({"created": created, "updated": updated}, f"Steam import: {created} new, {updated} updated.")
    elif action == "import-steam-owned":
        api_key = args.api_key or os.environ.get("EWT_STEAM_API_KEY", "")
        steam_id = args.steam_id or detect_steam_id()
        if not steam_id:
            raise EWTError(
                "No SteamID64 available. Pass --steam-id, or let EloWineTool "
                "read it from local Steam login data."
            )
        owned = fetch_owned_games(api_key, steam_id, timeout=args.timeout)
        plan = build_owned_plan(ctx.store, owned, ctx.runners)
        preview = format_owned_plan(plan, len(owned))
        ctx.emit({
            "owned": [item.to_dict() for item in owned],
            "changes": [entry.to_dict() for entry in plan],
            "read_only": not args.yes,
            "preview": preview,
            "api_key_source": "argument" if args.api_key else "environment" if api_key else "none",
        }, preview)
        if not args.yes:
            return
        created, updated = apply_owned_plan(ctx.store, plan)
        ctx.emit(
            {"created": created, "updated": updated},
            format_owned_plan(plan, len(owned), applied=True),
        )
    elif action == "import-roms":
        count = import_roms(
            ctx.store, ctx.settings, ctx.runners, args.directories,
            strict=bool(args.directories),
        )
        ctx.emit({"added": count}, f"Added {count} ROM(s).")
    elif action == "import-apks":
        count = import_apks(
            ctx.store, ctx.settings, ctx.runners, args.directories,
            strict=bool(args.directories),
        )
        ctx.emit({"added": count}, f"Added {count} Android game(s).")
    elif action == "import-launchers":
        counts = import_launchers(ctx.store, ctx.runners, args.launchers or LAUNCHERS)
        total = sum(counts.values())
        detail = ", ".join(f"{name}={count}" for name, count in counts.items())
        ctx.emit(counts, f"Launcher import: {total} game(s). {detail}")
    elif action == "import-minecraft":
        created, updated = import_minecraft(ctx.store, ctx.settings, ctx.runners)
        ctx.emit(
            {"created": created, "updated": updated},
            f"Minecraft import: {created} new, {updated} updated.",
        )
    elif action == "launch":
        game = _game_by_id(ctx, args.id)
        runner = ctx.runner(args.runner, game=game)
        prefix = _prefix_by_id(ctx, args.prefix) if args.prefix else None
        if not prefix and game.get("prefix_id"):
            prefix = ctx.store.get_prefix(game["prefix_id"])
        if (
            runner.type in PREFIX_TYPES | {"lepton"}
            and not prefix
            and not game.get("launch_command")
            and not game.get("launch_via_steam")
        ):
            prefix = ensure_game_prefix(game, ctx.store, ctx.settings, ctx.runners)
        argv, env, cwd = build_game_command(game, runner, prefix, ctx.settings, ctx.tools)
        proc = launch(
            game, runner, prefix, ctx.settings, ctx.paths, ctx.tools,
            wait=not args.no_wait, dry_run=args.dry_run,
            log_callback=(lambda _: None) if ctx.as_json else None,
        )
        returncode = getattr(proc, "returncode", None)
        ctx.emit(
            {
                "command": argv, "env": env, "cwd": cwd,
                "pid": getattr(proc, "pid", None), "returncode": returncode,
            },
            f"Launched {game['name']}" if proc else "Dry run complete",
        )
        if returncode not in (None, 0):
            raise EWTError(f"Game exited with status {returncode}")
    elif action == "desktop":
        if args.all and args.id:
            raise EWTError("Use either a game ID or --all, not both")
        if args.all:
            games = [
                game for game in ctx.store.games().values()
                if is_library_game(game)
            ]
        elif args.id:
            games = [_game_by_id(ctx, args.id)]
        else:
            raise EWTError("Provide a game ID or use --all")
        plan = build_desktop_entry_plan(games, ctx.paths)
        preview = describe_desktop_entry_plan(plan, dry_run=args.dry_run)
        ctx.emit({
            "dry_run": args.dry_run,
            "preview": preview,
            "entries": [item.to_dict() for item in plan],
        }, preview)
        if args.dry_run or not any(item.action in WRITE_ACTIONS for item in plan):
            return
        if not confirm_changes(args, preview):
            return
        written = apply_desktop_entry_plan(plan)
        created = [str(item.target) for item in plan if item.action == "create"]
        updated = [str(item.target) for item in plan if item.action == "update"]
        skipped = [item.to_dict() for item in plan if item.action not in WRITE_ACTIONS]
        ctx.emit({
            "created": created,
            "updated": updated,
            "written": [str(path) for path in written],
            "backups": [str(item.backup) for item in plan if item.backup],
            "skipped": skipped,
            "preview": preview,
        }, f"Wrote {len(written)} desktop entries "
           f"({len(created)} new, {len(updated)} refreshed); skipped {len(skipped)}")
    elif action == "steam-launch-options":
        game = _game_by_id(ctx, args.id)
        appid = str(game.get("steam_appid") or "")
        if not appid:
            raise EWTError(f"Game {game['name']} has no Steam app ID")
        if args.options is None:
            current = steam_launch_options().get(appid, "")
            ctx.emit(
                {"appid": appid, "launch_options": current},
                lambda: f"{appid}: {current or '(none)'}",
            )
            return
        if steam_is_running():
            raise EWTError("Steam is running; fully exit Steam before changing Launch Options")
        changes = propose_steam_changes(appid, args.options)
        preview = preview_changes(changes)
        if not preview:
            raise EWTError(f"No Steam config contains app ID {appid}, or options are unchanged")
        if args.dry_run:
            ctx.emit({"appid": appid, "preview": preview}, preview)
            return
        if not confirm_changes(args, preview):
            return
        report = apply_steam_options(appid, args.options, confirm=lambda _: True)
        ctx.emit(
            {
                "appid": appid, "launch_options": args.options,
                "files": [str(p) for p in report.updated],
                "backups": [str(p) for p in report.backups],
            },
            f"Set Steam Launch Options for {game['name']} with a backup of each config",
        )
    elif action == "controller":
        game = _game_by_id(ctx, args.id)
        appid = str(game.get("steam_appid") or "")
        current = steam_launch_options().get(appid, "") if appid else ""
        summary = describe_controller_handoff(game, ctx.settings, current)
        ctx.emit(
            summary,
            lambda: "\n".join([
                f"Profile: {summary['profile'] or '-'}",
                f"Backend: {summary['backend']}",
                f"Notes: {summary['notes'] or '-'}",
                f"Gamescope enabled: {summary['gamescope_enabled']}",
                f"Steam Launch Options: {summary['steam_launch_options'] or '-'}",
                "Read only: yes",
            ]),
        )
    elif action == "info":
        game = _game_by_id(ctx, args.id)
        runner = ctx.runner(game=game)
        prefix = ctx.store.get_prefix(game.get("prefix_id")) if game.get("prefix_id") else None
        data = dict(game, runner=runner.display_name, prefix=prefix["name"] if prefix else None)
        ctx.emit(data, lambda: "\n".join(f"{key}: {value}" for key, value in data.items()))


def cmd_minecraft(args: argparse.Namespace, ctx: Context) -> None:
    entries = detect_minecraft(ctx.settings, ctx.runners)
    if args.edition:
        entries = [entry for entry in entries if entry.edition.lower() == args.edition.lower()]
    ctx.emit(
        [entry.to_dict() for entry in entries],
        lambda: format_table(
            ["ID", "EDITION", "VERSION", "SOURCE", "RUNNER", "PATH"],
            [
                (entry.id, entry.edition, entry.version or "-", entry.source,
                 entry.runner_id or "-", entry.path)
                for entry in entries
            ],
        ),
    )


def cmd_steam_dependencies(args: argparse.Namespace, ctx: Context) -> None:
    """List Steam tools/runtimes/redistributables without changing them."""
    entries = discover_steam_dependencies()
    ctx.emit(
        [entry.to_dict() for entry in entries],
        lambda: format_table(
            ["APP ID", "NAME", "TYPE", "STATUS", "INSTALL PATH"],
            [
                (entry.appid, entry.name, entry.kind, entry.status, str(entry.path))
                for entry in entries
            ],
        ) if entries else "No Steam dependency apps found",
    )


def cmd_launchers(args: argparse.Namespace, ctx: Context) -> None:
    if args.action == "launch":
        needle = args.id.strip().lower()
        entries = detect_launchers(ctx.tools)
        launcher = next(
            (
                entry for entry in entries
                if needle == entry.id.lower() or needle == entry.name.lower()
            ),
            None,
        )
        if not launcher:
            raise EWTError(f"Unknown launcher {args.id!r}")
        preview = "\n".join([
            f"Launch {launcher.name} ({launcher.id})",
            f"Mode: {'metadata only' if launcher.metadata_only else 'launch'}",
            f"Command: {launcher.command_text or '-'}",
        ])
        launch_launcher(launcher, dry_run=True)
        if getattr(args, "dry_run", False):
            ctx.emit(
                {"id": launcher.id, "name": launcher.name, "preview": preview, "dry_run": True},
                preview + "\n\nDry run; nothing was launched.",
            )
            return
        launch_launcher(launcher)
        ctx.emit(
            {"id": launcher.id, "name": launcher.name, "launched": True},
            f"Launched {launcher.name}",
        )
        return
    if args.action == "config":
        found = launcher_config_views(args.launchers)
        if args.id:
            needle = args.id.lower()
            found = [
                view for view in found
                if needle == view.name.lower() or needle in view.config_file.lower()
            ]
        ctx.emit(
            [view.to_dict() for view in found],
            lambda: "\n\n".join(describe_view(view) for view in found) or "No launcher configs found",
        )
        return
    entries = detect_launchers(ctx.tools)
    ctx.emit(
        [entry.to_dict() for entry in entries],
        lambda: format_table(
            ["ID", "NAME", "KIND", "SOURCE", "MODE", "VERSION", "COMMAND"],
            [
                (entry.id, entry.name, entry.kind, entry.source,
                 "metadata" if entry.metadata_only else "launch",
                 entry.version or "-", entry.command_text)
                for entry in entries
            ],
        ),
    )


def cmd_scripts(args: argparse.Namespace, ctx: Context) -> None:
    """Inspect local installer metadata and optionally import inert notes."""
    views = []
    for raw_path in args.paths:
        path = Path(raw_path).expanduser()
        try:
            views.append(inspect_script(path, args.kind))
        except EWTError as exc:
            raise EWTError(f"{path}: {exc}") from exc

    summary = summarize_install_scripts(views)
    if args.action == "inspect":
        data = [view.to_dict() for view in views]
        ctx.emit(
            data,
            lambda: "\n\n".join(
                "\n".join([
                    f"{item['source_kind']}: {item.get('name') or item.get('title') or '(unnamed)'}",
                    f"File: {item['source_file']}",
                    f"Warnings: {', '.join(item['warnings']) or 'none'}",
                    "Metadata only; nothing was executed or downloaded.",
                ])
                for item in data
            ) or "No installer scripts inspected",
        )
        return

    records = [game_record_from_view(view) for view in views]
    existing_files = {
        str((game.get("installer") or {}).get("source_file") or "")
        for game in ctx.store.games().values()
    }
    fresh = [
        record for record in records
        if str(record["installer"]["source_file"]) not in existing_files
    ]
    if args.dry_run or not args.yes:
        ctx.emit(
            {
                "preview": [game_record_from_view(view) for view in views],
                "would_import": len(fresh),
                "summary": summary,
            },
            lambda: "\n".join([
                "Preview only; no library changes were made.",
                f"Would import {len(fresh)} metadata-only record(s).",
                "Re-run with --yes to save them to the library.",
            ]),
        )
        return

    added: list[str] = []
    with ctx.store.transaction():
        for record in fresh:
            added.append(ctx.store.add_game(record))
    ctx.emit(
        {"added": added, "skipped": len(records) - len(fresh), "summary": summary},
        f"Imported {len(added)} metadata-only installer record(s); nothing was executed or downloaded.",
    )


def cmd_verbs(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        verbs = list_verbs(args.tool)
        if args.search:
            needle = args.search.lower()
            verbs = [
                verb for verb in verbs
                if needle in verb.id.lower() or needle in verb.description.lower()
            ]
        if args.category:
            category = args.category.lower()
            verbs = [verb for verb in verbs if verb.category == category]
        if args.downloadable_only:
            verbs = [verb for verb in verbs if verb.downloadable]
        ctx.emit(
            [verb.to_dict() for verb in verbs],
            lambda: format_table(
                ["ID", "CATEGORY", "DESCRIPTION", "DOWNLOADABLE"],
                [
                    (verb.id, verb.category, verb.description,
                     "yes" if verb.downloadable else "no")
                    for verb in verbs
                ],
            ),
        )
    elif action == "sets":
        sets = list(ctx.store.verb_sets().values())
        ctx.emit(
            sets,
            lambda: format_table(
                ["ID", "NAME", "VERBS"],
                [(item["id"], item["name"], " ".join(item["verbs"])) for item in sets],
            ),
        )
    elif action == "save":
        record = save_verb_set(ctx.store, args.name, args.verbs, args.notes or "")
        ctx.emit(record, f"Saved verb set {record['name']} ({record['id']})")
    elif action == "apply":
        prefix = _prefix_by_id(ctx, args.id)
        if args.set_id:
            saved = ctx.store.get_verb_set(args.set_id)
            if not saved:
                raise EWTError(f"Unknown verb set {args.set_id!r}")
            verbs = normalize_verbs(saved.get("verbs", []))
        else:
            verbs = normalize_verbs(args.verbs or [])
        if args.dry_run:
            tool = args.tool or ctx.tools.get("winetricks") or "winetricks"
            preview = describe_apply(prefix, verbs, tool)
            ctx.emit(
                {"prefix": prefix["path"], "verbs": verbs, "command": preview},
                preview,
            )
            return
        runner = ctx.runner(args.runner, prefix=prefix)
        proc = apply_verbs(runner, prefix, verbs, ctx.settings, ctx.tools)
        output = (proc.stdout or "") + (proc.stderr or "")
        ctx.emit(
            {"verbs": verbs, "returncode": proc.returncode, "output": output},
            output.strip() or f"winetricks completed (status {proc.returncode})",
        )
    elif action == "remove-set":
        ctx.store.remove_verb_set(args.id)
        ctx.emit({"removed": args.id}, f"Removed verb set {args.id}")


def cmd_protontricks(args: argparse.Namespace, ctx: Context) -> None:
    """Apply Protontricks verbs or launch an EXE through Protontricks."""
    game = _game_by_id(ctx, args.id)
    action = args.action

    if action == "verbs":
        if args.set_id:
            saved = ctx.store.get_verb_set(args.set_id)
            if not saved:
                raise EWTError(f"Unknown verb set {args.set_id!r}")
            verbs = normalize_verbs(saved.get("verbs", []))
        else:
            verbs = normalize_verbs(args.verbs or [])
        preview = describe_protontricks_verbs(game, verbs, ctx.tools)
        if args.dry_run:
            ctx.emit(
                {"game": game["id"], "appid": game.get("steam_appid"), "verbs": verbs, "command": preview},
                preview,
            )
            return
        if not confirm_changes(args, preview):
            return
        proc = apply_protontricks_verbs(game, verbs, ctx.tools)
        output = (proc.stdout or "") + (proc.stderr or "")
        ctx.emit(
            {"verbs": verbs, "returncode": proc.returncode, "output": output},
            output.strip() or f"Protontricks completed (status {proc.returncode})",
        )
        if proc.returncode != 0:
            raise EWTError(f"Protontricks exited with status {proc.returncode}")
        return

    exe = args.exe or game.get("exe") or game.get("rom")
    game_args = args.game_args if args.game_args is not None else game.get("args", "")
    preview = describe_protontricks_launch(game, exe, game_args, ctx.tools)
    if args.dry_run:
        ctx.emit(
            {"game": game["id"], "appid": game.get("steam_appid"), "command": preview},
            preview,
        )
        return
    if not confirm_changes(args, preview):
        return
    runner = ctx.runner(args.runner, game=game)
    launch_game = dict(
        game,
        exe=exe,
        args=game_args,
        use_protontricks=True,
        launch_via_steam=False,
        launch_command=None,
    )
    proc = launch(
        launch_game, runner, None, ctx.settings, ctx.paths, ctx.tools,
        wait=not args.no_wait,
        log_callback=(lambda _: None) if ctx.as_json else None,
    )
    ctx.emit(
        {"command": preview, "pid": getattr(proc, "pid", None)},
        f"Launched {game['name']} through Protontricks",
    )


def cmd_templates(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        items = list(ctx.store.templates().values())
        ctx.emit(
            items,
            lambda: format_table(
                ["ID", "NAME", "ARCH", "RUNNER", "VERBS"],
                [
                    (
                        item["id"], item["name"], item.get("arch", ""),
                        item.get("runner_id") or "-", " ".join(template_verbs(ctx.store, item)) or "-",
                    )
                    for item in items
                ],
            ),
        )
        return
    if action == "info":
        template = ctx.store.get_template(args.id)
        if not template:
            raise EWTError(f"Unknown template {args.id!r}")
        data = dict(template, verbs=template_verbs(ctx.store, template))
        ctx.emit(data, lambda: "\n".join(f"{key}: {value}" for key, value in data.items()))
        return
    if action == "save":
        prefix = _prefix_by_id(ctx, args.from_id)
        record = template_from_prefix(
            ctx.store, args.name, prefix, args.verbs or [], args.set_id, args.notes or "",
        )
        ctx.emit(record, f"Saved prefix template {record['name']} ({record['id']})")
        return
    if action == "apply":
        prefix = _prefix_by_id(ctx, args.id)
        template = ctx.store.get_template(args.template_id)
        if not template:
            raise EWTError(f"Unknown template {args.template_id!r}")
        verbs = template_verbs(ctx.store, template)
        if args.dry_run:
            tool = ctx.tools.get("winetricks") or "winetricks"
            preview = describe_template_apply(prefix, template, verbs, tool)
            ctx.emit(
                {
                    "prefix": prefix["path"], "template": template["id"],
                    "verbs": verbs, "preview": preview,
                },
                preview,
            )
            return
        result = apply_template(ctx.store, prefix["id"], template["id"])
        suffix = (
            f" Pending verbs: {' '.join(verbs)} (run 'ewt verbs apply' to install)."
            if verbs else ""
        )
        ctx.emit(result, f"Applied template {template['name']} to {prefix['name']}.{suffix}")
        return
    if action == "clone":
        prefix = _prefix_by_id(ctx, args.id)
        if args.dry_run:
            base = slugify(args.name) or "prefix"
            target = (Path(str(ctx.settings.get("prefixes_dir"))) / base).expanduser()
            ctx.emit(
                {"source": prefix["path"], "name": args.name, "target_hint": str(target)},
                f"Would clone metadata from {prefix['name']} into a new prefix named {args.name}\n"
                "The prefix directory is created on first use; no files are copied.",
            )
            return
        clone = clone_prefix(ctx.store, prefix["id"], args.name, ctx.settings)
        ctx.emit(
            clone,
            f"Cloned {prefix['name']} into {clone['name']} at {clone['path']} (metadata only)",
        )
        return
    if action == "remove":
        ctx.store.remove_template(args.id)
        ctx.emit({"removed": args.id}, f"Removed prefix template {args.id}")


def cmd_lutris(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "list":
        found = [describe_lutris_config(entry) for entry in lutris_configs()]
        ctx.emit(
            found,
            lambda: format_table(
                ["ID", "NAME", "RUNNER", "PREFIX", "WINE VERSION", "CONFIG"],
                [
                    (item["id"], item["name"], item["runner"], item["prefix"] or "-",
                     item["wine_version"] or "-", item["config_file"])
                    for item in found
                ],
            ),
        )
        return
    entry = find_lutris_config(args.id)
    info = describe_lutris_config(entry)
    if action == "info":
        ctx.emit(info, lambda: "\n".join(f"{key}: {value}" for key, value in info.items()))
        return
    values = parse_lutris_edits(args.values)
    preview = preview_changes([propose_lutris_change(entry, values)])
    if not preview:
        ctx.emit({"changed": False, "config_file": info["config_file"]}, "No Lutris config changes")
        return
    if args.dry_run:
        ctx.emit({"config_file": info["config_file"], "preview": preview}, preview)
        return
    if not confirm_changes(args, preview):
        return
    report = apply_lutris_config(entry, values, confirm=lambda _: True)
    ctx.emit(
        {
            "config_file": info["config_file"],
            "backups": [str(path) for path in report.backups],
            "updated": [str(path) for path in report.updated],
        },
        f"Updated Lutris config for {entry.name}; backup saved",
    )


def create_desktop_entry(game: dict[str, Any], paths: Paths) -> Path:
    """Low-level single-game writer; higher-level flows use the safety plan."""
    if not is_game_installed(game):
        raise EWTError("Cannot create a desktop entry for a game that is not installed")
    return write_desktop_entry(game, paths.desktop_dir, desktop_launcher_command())


# -- config / doctor -----------------------------------------------------
def cmd_config(args: argparse.Namespace, ctx: Context) -> None:
    action = args.action
    if action == "show":
        ctx.emit(ctx.settings.data, lambda: json.dumps(ctx.settings.data, indent=2))
    elif action == "set":
        value: Any = args.value
        if value.lower() in {"true", "false"}:
            value = value.lower() == "true"
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (list, dict, int, float)) and not (isinstance(parsed, int) and value.isdigit()):
                value = parsed
        except (ValueError, TypeError):
            pass
        ctx.settings.set(args.key, value)
        ctx.settings.save()
        ctx.emit({args.key: value}, f"Set {args.key} = {value}")
    elif action == "paths":
        names = (
            "config", "data", "settings_file", "state_file", "recipes_dir", "fixes_dir",
            "prefixes_dir", "logs_dir", "cache_dir", "desktop_dir",
        )
        data = {name: str(getattr(ctx.paths, name)) for name in names}
        ctx.emit(data, lambda: "\n".join(f"{k}: {v}" for k, v in data.items()))
    elif action == "edit":
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
        import subprocess

        subprocess.run([editor, str(ctx.paths.settings_file)], check=False)


def build_doctor_report(ctx: Context) -> dict[str, Any]:
    """Build the shared read-only setup report used by the CLI and GUI."""
    runners = ctx.runners
    installed = [r for r in runners if r.installed]
    uninstalled = [r for r in runners if not r.installed]
    tools = ctx.tools
    recipes = load_recipes(ctx.paths)
    warnings: list[str] = []
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        gtk_available = True
    except (ImportError, ValueError) as exc:
        gtk_available = False
        warnings.append(f"GTK 3/PyGObject unavailable; ewt gui will not start: {exc}")
    if not any(r.type in PREFIX_TYPES for r in installed):
        warnings.append("No Wine/Proton runner found")
    fixes_dir = expand(ctx.settings.get("fixes_dir"))
    if not fixes_dir.is_dir():
        warnings.append(f"Fixes directory missing: {fixes_dir}")
    if not recipes:
        warnings.append("No fix recipes generated (run 'ewt fixes scan')")
    if not tools.get("gamemoderun"):
        warnings.append("gamemoderun not found")
    lepton_installed = any(r.type == "lepton" for r in installed)
    waydroid_installed = any(r.type == "waydroid" for r in installed)
    if ctx.discovery.runners() and not (lepton_installed or waydroid_installed):
        warnings.append("No Android APK runner found (Waydroid or Lepton)")
    if lepton_installed and os.uname().machine != "aarch64":
        detail = "; Waydroid is available for APKs" if waydroid_installed else ""
        warnings.append(
            f"Lepton is an aarch64-only compatibility tool; this {os.uname().machine} host cannot run it{detail}"
        )
    elif lepton_installed and not shutil.which("podman"):
        warnings.append("Lepton found but podman is not installed")
    counts: dict[str, int] = {}
    for runner in installed:
        counts[runner.type] = counts.get(runner.type, 0) + 1
    minecraft_entries = detect_minecraft(ctx.settings, ctx.runners)
    return {
        "version": __version__,
        "gtk_available": gtk_available,
        "runners": counts,
        "runners_installed": len(installed),
        "runners_uninstalled": len(uninstalled),
        "tools": tools,
        "games": len(ctx.store.games()),
        "prefixes": len(ctx.store.prefixes()),
        "fix_recipes": len(recipes),
        "minecraft_detected": len(minecraft_entries),
        "minecraft_java": sum(1 for entry in minecraft_entries if entry.edition == "Java"),
        "minecraft_bedrock": sum(1 for entry in minecraft_entries if entry.edition == "Bedrock"),
        "warnings": warnings,
    }


def describe_doctor_report(data: dict[str, Any]) -> str:
    """Render a doctor report in the same shape for both interfaces."""
    counts = data.get("runners") or {}
    return "\n".join([
        f"EloWineTool {data.get('version', __version__)}",
        f"Runners: {data.get('runners_installed', 0)} installed, "
        f"{data.get('runners_uninstalled', 0)} uninstalled catalog versions",
        "Installed: " + (", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "none"),
        f"Games: {data.get('games', 0)}  Prefixes: {data.get('prefixes', 0)}  "
        f"Fix recipes: {data.get('fix_recipes', 0)}",
        f"Minecraft: {data.get('minecraft_detected', 0)} detected "
        f"({data.get('minecraft_java', 0)} Java, {data.get('minecraft_bedrock', 0)} Bedrock)",
        "Tools: " + ", ".join(sorted(data.get("tools") or {})),
        "Warnings: " + ("; ".join(data.get("warnings") or []) or "none"),
    ])


def cmd_doctor(args: argparse.Namespace, ctx: Context) -> None:
    report = build_doctor_report(ctx)
    ctx.emit(report, lambda: describe_doctor_report(report))


# -- argparse ------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ewt", description="EloWineTool - universal Linux game launcher")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    runners = sub.add_parser("runners", help="discover and manage runners")
    runners_sub = runners.add_subparsers(dest="action", required=True)
    r_list = runners_sub.add_parser("list"); r_list.add_argument("--type", choices=RUNNER_TYPES)
    r_list.add_argument(
        "--recommended-only", action="store_true",
        help="show one recommended build per runner family",
    )
    status_filter = r_list.add_mutually_exclusive_group()
    status_filter.add_argument("--installed-only", action="store_true", help="hide catalog versions that are not installed")
    status_filter.add_argument("--uninstalled", action="store_true", help="show only catalog versions that are not installed")
    runners_sub.add_parser("refresh")
    r_info = runners_sub.add_parser("info"); r_info.add_argument("id")
    for action in ("enable", "disable"):
        p = runners_sub.add_parser(action); p.add_argument("id")
    runners_sub.add_parser("tools")
    r_available = runners_sub.add_parser(
        "available", help="read-only upstream availability check; never downloads",
    )
    r_available.add_argument("--type", choices=RUNNER_TYPES)
    r_available.add_argument(
        "--offline", action="store_true",
        help="compare against the bundled catalog instead of fetching metadata",
    )
    r_available.add_argument("--timeout", type=float, default=15.0)

    prefixes = sub.add_parser("prefixes", help="manage Wine/Proton prefixes")
    prefixes_sub = prefixes.add_subparsers(dest="action", required=True)
    prefixes_sub.add_parser("list")
    p_create = prefixes_sub.add_parser("create")
    p_create.add_argument("name"); p_create.add_argument("--runner"); p_create.add_argument("--arch", default="win64", choices=["win32", "win64"]); p_create.add_argument("--path")
    p_delete = prefixes_sub.add_parser("delete"); p_delete.add_argument("id"); p_delete.add_argument("--keep-files", action="store_true")
    p_delete.add_argument("--force", action="store_true", help="also delete files from externally owned prefixes")
    p_info = prefixes_sub.add_parser("info"); p_info.add_argument("id")
    p_health = prefixes_sub.add_parser("health", help="read-only prefix diagnostics")
    p_health.add_argument("id")
    p_config = prefixes_sub.add_parser("config", help="read or edit prefix Wine/Proton settings")
    p_config.add_argument("id"); p_config.add_argument("values", nargs="*", help="key=value pairs; omit to read")
    for action in ("winecfg", "regedit", "repair"):
        p = prefixes_sub.add_parser(action); p.add_argument("id"); p.add_argument("--runner")
    p_wt = prefixes_sub.add_parser("winetricks"); p_wt.add_argument("id"); p_wt.add_argument("verbs", nargs="*"); p_wt.add_argument("--runner"); p_wt.add_argument("--dry-run", action="store_true"); p_wt.add_argument("--tool")
    p_run = prefixes_sub.add_parser("run", help="run an EXE inside a managed prefix")
    p_run.add_argument("id"); p_run.add_argument("exe"); p_run.add_argument("--args"); p_run.add_argument("--runner"); p_run.add_argument("--no-wait", action="store_true"); p_run.add_argument("--dry-run", action="store_true")
    p_short = prefixes_sub.add_parser("shortcut", help="create a desktop shortcut for an EXE in a prefix")
    p_short.add_argument("id"); p_short.add_argument("exe"); p_short.add_argument("--name"); p_short.add_argument("--args"); p_short.add_argument("--runner")

    programs = sub.add_parser("programs", help="discover installed Windows programs in a prefix")
    programs_sub = programs.add_subparsers(dest="action", required=True)
    p_scan = programs_sub.add_parser("scan"); p_scan.add_argument("id")
    for action in ("add", "shortcut"):
        p = programs_sub.add_parser(action); p.add_argument("id"); p.add_argument("program_id")
        p.add_argument("--runner"); p.add_argument("--dry-run", action="store_true")
        p.add_argument("--yes", action="store_true", help="confirm the previewed change")

    drives = sub.add_parser("drives", help="view and manage Wine drive mappings")
    drives_sub = drives.add_subparsers(dest="action", required=True)
    p_drives = drives_sub.add_parser("list"); p_drives.add_argument("id")
    p_drive_add = drives_sub.add_parser("add"); p_drive_add.add_argument("id"); p_drive_add.add_argument("letter"); p_drive_add.add_argument("target")
    p_drive_remove = drives_sub.add_parser("remove"); p_drive_remove.add_argument("id"); p_drive_remove.add_argument("letter")
    for p in (p_drive_add, p_drive_remove):
        p.add_argument("--dry-run", action="store_true"); p.add_argument("--yes", action="store_true", help="confirm the previewed change")

    backup = sub.add_parser("backup", help="export and restore prefix backups")
    backup_sub = backup.add_subparsers(dest="action", required=True)
    p_export = backup_sub.add_parser("export"); p_export.add_argument("id"); p_export.add_argument("target"); p_export.add_argument("--files", action="store_true", help="include prefix files, not just metadata")
    p_restore = backup_sub.add_parser("restore"); p_restore.add_argument("archive"); p_restore.add_argument("--prefix")
    for p in (p_export, p_restore):
        p.add_argument("--dry-run", action="store_true"); p.add_argument("--yes", action="store_true", help="confirm the previewed change")

    profiles = sub.add_parser("profiles", help="performance presets and portable config profiles")
    profiles_sub = profiles.add_subparsers(dest="action", required=True)
    profiles_sub.add_parser("list")
    p_save = profiles_sub.add_parser("save"); p_save.add_argument("name"); p_save.add_argument("--dxvk-hud"); p_save.add_argument("--mangohud", action="store_true"); p_save.add_argument("--vkbasalt", action="store_true"); p_save.add_argument("--fsr", action="store_true"); p_save.add_argument("--frame-cap"); p_save.add_argument("--sync-mode", default="auto", choices=SYNC_MODES)
    p_remove = profiles_sub.add_parser("remove"); p_remove.add_argument("id")
    for action, needs_id in (("apply", True), ("dry-run", True)):
        p = profiles_sub.add_parser(action)
        if needs_id:
            p.add_argument("id")
        p.add_argument("--game"); p.add_argument("--prefix")
    p_apply = profiles_sub.choices["apply"]
    p_apply.add_argument("--yes", action="store_true", help="confirm the previewed change")
    p_export_profile = profiles_sub.add_parser("export"); p_export_profile.add_argument("target")
    p_import_profile = profiles_sub.add_parser("import"); p_import_profile.add_argument("source")
    for p in (p_export_profile, p_import_profile):
        p.add_argument("--dry-run", action="store_true"); p.add_argument("--yes", action="store_true", help="confirm the previewed change")

    known = sub.add_parser("known-configs", help="import and apply path-free known launcher configs")
    known_sub = known.add_subparsers(dest="action", required=True)
    known_sub.add_parser("list")
    k_import = known_sub.add_parser("import"); k_import.add_argument("source")
    k_import.add_argument("--dry-run", action="store_true")
    k_import.add_argument("--yes", action="store_true", help="confirm the previewed import")
    k_info = known_sub.add_parser("info"); k_info.add_argument("id")
    for action in ("apply", "remove"):
        parser_action = known_sub.add_parser(action)
        parser_action.add_argument("id")
        parser_action.add_argument("--dry-run", action="store_true")
        parser_action.add_argument("--yes", action="store_true", help="confirm the previewed change")

    fixes = sub.add_parser("fixes", help="manage fix recipes")
    fixes_sub = fixes.add_subparsers(dest="action", required=True)
    f_scan = fixes_sub.add_parser("scan"); f_scan.add_argument("--force", action="store_true", help="rebuild curated recipes and reset their review state")
    fixes_sub.add_parser("list")
    f_info = fixes_sub.add_parser("info"); f_info.add_argument("id")
    f_edit = fixes_sub.add_parser("edit"); f_edit.add_argument("id")
    f_review = fixes_sub.add_parser("review"); f_review.add_argument("id")
    f_apply = fixes_sub.add_parser("apply")
    f_apply.add_argument("id"); f_apply.add_argument("--game"); f_apply.add_argument("--prefix"); f_apply.add_argument("--runner"); f_apply.add_argument("--dry-run", action="store_true")
    f_revert = fixes_sub.add_parser("revert"); f_revert.add_argument("index", type=int, nargs="?")
    fixes_sub.add_parser("applied")
    fixes_sub.add_parser("source")
    p_suggest = fixes_sub.add_parser("suggest", help="read-only dependency and fix suggestions")
    p_suggest.add_argument("--prefix"); p_suggest.add_argument("--game")

    games = sub.add_parser("games", help="manage and launch games")
    games_sub = games.add_subparsers(dest="action", required=True)
    g_list = games_sub.add_parser("list")
    g_list.add_argument(
        "--installed-only", action="store_true", help="hide owned games that are not installed",
    )
    g_add = games_sub.add_parser("add")
    g_add.add_argument("name"); g_add.add_argument("--exe"); g_add.add_argument("--rom"); g_add.add_argument("--apk")
    g_add.add_argument("--runner"); g_add.add_argument("--steam-appid"); g_add.add_argument("--game-args", dest="game_args"); g_add.add_argument("--workdir"); g_add.add_argument("--core"); g_add.add_argument("--notes")
    g_add.add_argument("--protontricks", action="store_true", help="launch this Proton game through Protontricks")
    g_edit = games_sub.add_parser("edit"); g_edit.add_argument("id"); g_edit.add_argument("values", nargs="+", help="key=value pairs")
    g_remove = games_sub.add_parser("remove"); g_remove.add_argument("id")
    g_scan = games_sub.add_parser("scan"); g_scan.add_argument("directory")
    games_sub.add_parser("import-steam")
    g_owned = games_sub.add_parser(
        "import-steam-owned",
        help=f"preview/import owned Steam game metadata (get a key at {API_KEY_URL})",
    )
    g_owned.add_argument("--steam-id", help="SteamID64; auto-detected from local Steam data when possible")
    g_owned.add_argument(
        "--api-key", help=f"Steam Web API key from {API_KEY_URL}; defaults to EWT_STEAM_API_KEY",
    )
    g_owned.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    g_owned.add_argument("--yes", action="store_true", help="confirm the previewed metadata import")
    g_roms = games_sub.add_parser("import-roms"); g_roms.add_argument("directories", nargs="*")
    g_apks = games_sub.add_parser("import-apks"); g_apks.add_argument("directories", nargs="*")
    g_launchers = games_sub.add_parser("import-launchers")
    g_launchers.add_argument("launchers", nargs="*", choices=LAUNCHERS)
    games_sub.add_parser("import-minecraft")
    g_launch = games_sub.add_parser("launch")
    g_launch.add_argument("id"); g_launch.add_argument("--runner"); g_launch.add_argument("--prefix"); g_launch.add_argument("--no-wait", action="store_true"); g_launch.add_argument("--dry-run", action="store_true")
    g_desktop = games_sub.add_parser(
        "desktop", help="create or refresh desktop entries for one game or --all",
    )
    g_desktop.add_argument("id", nargs="?", help="game ID (omit with --all)")
    g_desktop.add_argument("--all", action="store_true", help="process the whole library")
    g_desktop.add_argument("--dry-run", action="store_true", help="preview without writing")
    g_desktop.add_argument("--yes", action="store_true", help="confirm the previewed writes")
    g_steamopts = games_sub.add_parser("steam-launch-options", help="read or set Steam Launch Options")
    g_steamopts.add_argument("id")
    g_steamopts.add_argument("options", nargs="?", help="set options; omit to show current")
    g_steamopts.add_argument("--dry-run", action="store_true")
    g_steamopts.add_argument("--yes", action="store_true", help="confirm the previewed write")
    g_controller = games_sub.add_parser(
        "controller", help="read-only controller handoff summary",
    )
    g_controller.add_argument("id")
    g_info = games_sub.add_parser("info"); g_info.add_argument("id")

    config = sub.add_parser("config", help="settings")
    config_sub = config.add_subparsers(dest="action", required=True)
    config_sub.add_parser("show")
    c_set = config_sub.add_parser("set"); c_set.add_argument("key"); c_set.add_argument("value")
    config_sub.add_parser("paths")
    config_sub.add_parser("edit")

    sub.add_parser(
        "steam-dependencies",
        help="list read-only Steam tools, runtimes and redistributables",
    )

    launchers = sub.add_parser("launchers", help="inspect and launch detected launcher apps")
    launchers_sub = launchers.add_subparsers(dest="action", required=True)
    launchers_sub.add_parser("list")
    l_launch = launchers_sub.add_parser("launch", help="launch a detected launcher app")
    l_launch.add_argument("id", help="launcher ID or display name")
    l_launch.add_argument("--dry-run", action="store_true", help="preview without launching")
    l_config = launchers_sub.add_parser("config", help="read launcher configuration views")
    l_config.add_argument("--launcher", dest="launchers", action="append", choices=LAUNCHERS)
    l_config.add_argument("--id", help="filter by view name or config path")

    verbs = sub.add_parser("verbs", help="browse and apply winetricks verbs")
    verbs_sub = verbs.add_subparsers(dest="action", required=True)
    v_list = verbs_sub.add_parser("list"); v_list.add_argument("--search"); v_list.add_argument("--category"); v_list.add_argument("--downloadable-only", action="store_true"); v_list.add_argument("--tool")
    verbs_sub.add_parser("sets")
    v_save = verbs_sub.add_parser("save"); v_save.add_argument("name"); v_save.add_argument("verbs", nargs="+"); v_save.add_argument("--notes")
    v_apply = verbs_sub.add_parser("apply"); v_apply.add_argument("id"); v_apply.add_argument("verbs", nargs="*"); v_apply.add_argument("--set", dest="set_id"); v_apply.add_argument("--runner"); v_apply.add_argument("--dry-run", action="store_true"); v_apply.add_argument("--tool")
    v_remove = verbs_sub.add_parser("remove-set"); v_remove.add_argument("id")

    protontricks = sub.add_parser("protontricks", help="use Protontricks with Steam Proton games")
    protontricks_sub = protontricks.add_subparsers(dest="action", required=True)
    pt_verbs = protontricks_sub.add_parser("verbs", help="apply winetricks verbs through Protontricks")
    pt_verbs.add_argument("id"); pt_verbs.add_argument("verbs", nargs="*")
    pt_verbs.add_argument("--set", dest="set_id", help="use a saved verb set")
    pt_verbs.add_argument("--dry-run", action="store_true")
    pt_verbs.add_argument("--yes", action="store_true", help="confirm the previewed action")
    pt_launch = protontricks_sub.add_parser("launch", help="run an EXE through protontricks-launch")
    pt_launch.add_argument("id"); pt_launch.add_argument("--exe"); pt_launch.add_argument("--args", dest="game_args")
    pt_launch.add_argument("--runner"); pt_launch.add_argument("--no-wait", action="store_true")
    pt_launch.add_argument("--dry-run", action="store_true")
    pt_launch.add_argument("--yes", action="store_true", help="confirm the previewed action")

    templates = sub.add_parser("templates", help="save, apply and clone prefix profiles")
    templates_sub = templates.add_subparsers(dest="action", required=True)
    templates_sub.add_parser("list")
    t_info = templates_sub.add_parser("info"); t_info.add_argument("id")
    t_save = templates_sub.add_parser("save")
    t_save.add_argument("name"); t_save.add_argument("--from", dest="from_id", required=True)
    t_save.add_argument("--set", dest="set_id"); t_save.add_argument("--verbs", nargs="*"); t_save.add_argument("--notes")
    t_apply = templates_sub.add_parser("apply")
    t_apply.add_argument("id"); t_apply.add_argument("template_id"); t_apply.add_argument("--dry-run", action="store_true")
    t_clone = templates_sub.add_parser("clone")
    t_clone.add_argument("id"); t_clone.add_argument("name"); t_clone.add_argument("--dry-run", action="store_true")
    t_remove = templates_sub.add_parser("remove"); t_remove.add_argument("id")

    scripts = sub.add_parser(
        "scripts", help="read-only inspection of local Lutris/PlayOnLinux installer metadata",
    )
    scripts_sub = scripts.add_subparsers(dest="action", required=True)
    for action in ("inspect", "import"):
        parser_action = scripts_sub.add_parser(action)
        parser_action.add_argument("paths", nargs="+", help="explicit local script paths")
        parser_action.add_argument(
            "--kind", choices=["auto", "lutris", "pol"], default="auto",
            help="script format; auto detects from file extension",
        )
        if action == "import":
            parser_action.add_argument("--dry-run", action="store_true")
            parser_action.add_argument(
                "--yes", action="store_true", help="confirm saving metadata notes to the library",
            )

    lutris = sub.add_parser("lutris", help="inspect and configure Lutris games")
    lutris_sub = lutris.add_subparsers(dest="action", required=True)
    lutris_sub.add_parser("list")
    l_info = lutris_sub.add_parser("info"); l_info.add_argument("id")
    l_edit = lutris_sub.add_parser("edit"); l_edit.add_argument("id"); l_edit.add_argument("values", nargs="+", help="key=value pairs"); l_edit.add_argument("--dry-run", action="store_true"); l_edit.add_argument("--yes", action="store_true", help="confirm the previewed write")

    minecraft = sub.add_parser("minecraft", help="detect installed Minecraft editions")
    minecraft_sub = minecraft.add_subparsers(dest="action", required=True)
    m_list = minecraft_sub.add_parser("list")
    m_list.add_argument("--edition", choices=["Java", "Bedrock"], help="show only one edition")

    sub.add_parser("doctor", help="sanity check your setup")
    sub.add_parser("gui", help="launch the GTK interface")
    return parser


HANDLERS: dict[str, Callable[[argparse.Namespace, Context], None]] = {
    "runners": cmd_runners,
    "prefixes": cmd_prefixes,
    "fixes": cmd_fixes,
    "programs": cmd_programs,
    "drives": cmd_drives,
    "backup": cmd_backup,
    "profiles": cmd_profiles,
    "known-configs": cmd_known_configs,
    "games": cmd_games,
    "steam-dependencies": cmd_steam_dependencies,
    "launchers": cmd_launchers,
    "scripts": cmd_scripts,
    "verbs": cmd_verbs,
    "protontricks": cmd_protontricks,
    "templates": cmd_templates,
    "lutris": cmd_lutris,
    "minecraft": cmd_minecraft,
    "config": cmd_config,
    "doctor": cmd_doctor,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "gui":
            from .gui import main as gui_main

            return gui_main()
        ctx = Context(as_json=args.json)
        HANDLERS[args.command](args, ctx)
        return 0
    except EWTError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
