import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from elowinetool import __version__  # noqa: E402
from elowinetool.catalog import (  # noqa: E402
    MISSING_BINARY,
    filter_runners,
    load_catalog,
    merge_catalog,
    variant_key,
)
from elowinetool.cli import (  # noqa: E402
    build_parser,
    cmd_backup,
    cmd_drives,
    cmd_runners,
    cmd_games,
    cmd_known_configs,
    cmd_launchers,
    cmd_protontricks,
    cmd_lutris,
    cmd_prefixes,
    cmd_profiles,
    cmd_programs,
    cmd_scripts,
    cmd_steam_dependencies,
)
from elowinetool.config_bridge import FileChange, apply_changes, preview_changes  # noqa: E402
from elowinetool.config_profiles import (  # noqa: E402
    create_profile,
    export_profile,
    import_preview,
    import_profile,
    read_profile,
    sanitize,
)
from elowinetool.dependency_suggestions import describe_suggestions, suggest  # noqa: E402
from elowinetool.drive_manager import (  # noqa: E402
    apply_change as apply_drive_change,
    describe_change as describe_drive_change,
    describe_drives,
    list_drives,
    propose_add as propose_drive_add,
    propose_remove as propose_drive_remove,
)
from elowinetool.covers import (  # noqa: E402
    _apk_splash_cover,
    _minecraft_cover_url,
    clear_cover_caches,
    cover_path,
    ensure_cover,
    ensure_covers,
)
from elowinetool.discovery import CORE_NAMES, Discovery  # noqa: E402
from elowinetool.fixes import (  # noqa: E402
    apply_fix,
    generate_recipe,
    get_recipe,
    load_recipes,
    revert_fix,
    save_recipe,
    scan_fixes_dir,
)
from elowinetool.game_editor import is_steam_game, relevant_game_fields  # noqa: E402
from elowinetool.installer_metadata import (  # noqa: E402
    game_record_from_view,
    inspect_script,
    parse_lutris_installer_text,
    parse_pol_script_text,
    summarize_install_scripts,
)
from elowinetool.game_fields import (  # noqa: E402
    build_game_changes,
    game_config_values,
    parse_controller,
    parse_env_text,
    parse_game_edits,
)
from elowinetool.games import (  # noqa: E402
    find_native_executable,
    import_apks,
    import_roms,
    import_steam,
    is_game_installed,
    make_game,
)
try:  # PyGObject is GUI-only; the CLI test suite must run without it.
    from elowinetool.gui import (  # noqa: E402
        App as GuiApp,
        GAME_FIELD_HELP,
        HELP,
        game_row,
    )
except ImportError as exc:  # pragma: no cover - depends on the host
    GuiApp = None  # type: ignore[assignment]
    game_row = None  # type: ignore[assignment]
    HELP = {}  # type: ignore[assignment]
    GAME_FIELD_HELP = {}  # type: ignore[assignment]
    GUI_IMPORT_ERROR = str(exc)
else:
    GUI_IMPORT_ERROR = ""
from elowinetool.launcher import (  # noqa: E402
    build_game_command,
    describe_controller_handoff,
    expected_steam_launch_options,
    runner_env,
)
from elowinetool.known_configs import (  # noqa: E402
    already_satisfied,
    apply_known_config,
    apply_preview,
    build_changes,
    describe_import,
    import_known_config,
    read_known_config,
    resolve_targets,
)
from elowinetool.launcher_config import describe_view, views as launcher_config_views  # noqa: E402
from elowinetool.steam_dependencies import (  # noqa: E402
    SteamDependency,
    discover as discover_steam_dependencies,
)
from elowinetool.steam_owned import (  # noqa: E402
    OwnedGame,
    apply_owned_plan,
    build_owned_plan,
    detect_steam_id,
    fetch_owned_games,
    format_owned_plan,
)
from elowinetool.launchers import (  # noqa: E402
    LAUNCHERS,
    METADATA_LAUNCHERS,
    _lutris_records,
    clear_launcher_caches,
    detect_launchers,
    import_launchers,
    launch_launcher,
)
from elowinetool.lutris_config import (  # noqa: E402
    apply_config as apply_lutris_config,
    describe as describe_lutris_config,
    find_config as find_lutris_config,
    list_configs as list_lutris_configs,
    parse_edits as parse_lutris_edits,
    propose_change as propose_lutris_change,
)
from elowinetool.minecraft import detect_minecraft, import_minecraft  # noqa: E402
from elowinetool.models import EMULATOR_TYPES, PREFIX_TYPES, STEAM_TOOL_TYPES, WINE_TYPES, FixRecipe, Runner  # noqa: E402
from elowinetool.performance_profiles import (  # noqa: E402
    apply_profile as apply_performance_profile,
    normalize_profile as normalize_performance_profile,
    profile_env,
    save_profile as save_performance_profile,
)
from elowinetool.paths import Paths, _migrate_legacy  # noqa: E402
from elowinetool.runner_availability import (  # noqa: E402
    RELEASE_SOURCES,
    AvailabilityReport,
    ReleaseInfo,
    SourceStatus,
    catalog_releases,
    check_installed,
    compare_installed,
    describe_availability,
    fetch_releases,
    parse_github_tags,
    parse_winehq_rss,
    validate_sources,
)
from elowinetool.prefix_fields import (  # noqa: E402
    build_prefix_changes,
    parse_prefix_edits,
    prefix_config,
    prefix_config_env,
    prefix_config_values,
)
from elowinetool.prefix_health import (  # noqa: E402
    ERROR,
    INFO,
    OK,
    WARNING,
    collect_health,
    describe_health,
    human_size,
)
from elowinetool.prefix_run import (  # noqa: E402
    create_shortcut,
    describe_run,
    run_exe,
    synthetic_game,
)
from elowinetool.prefix_templates import (  # noqa: E402
    apply_template,
    clone_prefix,
    describe_template_apply,
    require_managed,
    template_from_prefix,
    template_verbs,
)
from elowinetool.prefix_backup import (  # noqa: E402
    describe_export,
    read_archive,
    restore_prefix,
    export_prefix,
)
from elowinetool.prefixes import create_prefix, prefix_paths  # noqa: E402
from elowinetool.program_inventory import (  # noqa: E402
    describe_programs,
    parse_registry_uninstall,
    program_game,
    scan_programs,
)
from elowinetool import steam_compat  # noqa: E402
from elowinetool.steam_config import apply_options, propose_changes, propose_mapping_changes  # noqa: E402
from elowinetool.settings import Settings  # noqa: E402
from elowinetool.store import Store  # noqa: E402
from elowinetool.updater import (  # noqa: E402
    UpdatePackage,
    _extract_project,
    download_update,
    fetch_release,
    fetch_remote_version,
    install_update,
)
from elowinetool.utils import (  # noqa: E402
    EWTError,
    apk_package_id,
    format_table,
    parse_vdf,
    read_json,
    set_steam_launch_options,
    is_library_game,
    is_tool_app,
    slugify,
    steam_launch_options,
    steam_tool_kind,
)
from elowinetool.winetricks import (  # noqa: E402
    describe_apply as describe_verb_apply,
    normalize_verbs,
    parse_verb_list,
    save_verb_set,
)


class TestUtils(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("Proton - Experimental!"), "proton-experimental")
        self.assertEqual(slugify("E'lo Fix"), "elo-fix")

    def test_table(self):
        table = format_table(["A", "BB"], [["1", "2"]])
        self.assertIn("A", table)
        self.assertIn("-  --", table)

    def test_vdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "test.vdf"
            file.write_text('"root" { "0" { "appid" "123" "name" "Game" } }', encoding="utf-8")
            data = parse_vdf(file)
            self.assertEqual(data["root"]["0"]["appid"], "123")
            self.assertEqual(data["root"]["0"]["name"], "Game")

    def test_steam_tool_classification(self):
        self.assertEqual(
            steam_tool_kind("Steamworks Common Redistributables", "228980"),
            "Redistributable",
        )
        self.assertEqual(steam_tool_kind("Game", "228980"), "Redistributable")
        self.assertEqual(steam_tool_kind("Steam Linux Runtime 3.0 (sniper)", "123"), "Runtime")
        self.assertEqual(steam_tool_kind("Proton Experimental", "123"), "Proton")
        self.assertEqual(steam_tool_kind("Yume Nikki", "650700"), "")
        self.assertTrue(is_tool_app("Steamworks Common Redistributables", "228980"))
        self.assertFalse(is_tool_app("Yume Nikki", "650700"))
        self.assertFalse(is_library_game({
            "name": "Steamworks Common Redistributables", "steam_appid": "228980",
        }))
        self.assertTrue(is_library_game({"name": "Yume Nikki", "steam_appid": "650700"}))

    def test_steam_launch_options_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "steam"
            config = root / "userdata/123/config/localconfig.vdf"
            config.parent.mkdir(parents=True)
            config.write_text(
                '"UserLocalConfigStore"\n'
                '{\n'
                '\t"221640"\t\t"not-a-block"\n'
                '\t"Software"\n'
                '\t{\n'
                '\t\t"Valve"\n'
                '\t\t{\n'
                '\t\t\t"Steam"\n'
                '\t\t\t{\n'
                '\t\t\t\t"apps"\n'
                '\t\t\t\t{\n'
                '\t\t\t\t\t"221640"\n'
                '\t\t\t\t\t{\n'
                '\t\t\t\t\t\t"LastPlayed" "1"\n'
                '\t\t\t\t\t}\n'
                '\t\t\t\t}\n'
                '\t\t\t}\n'
                '\t\t}\n'
                '\t}\n'
                '}\n',
                encoding="utf-8",
            )
            self.assertEqual(steam_launch_options([root]), {})
            updated = set_steam_launch_options(
                "221640", "gamescope --display-index 0 -f -- %command%", [root]
            )
            self.assertEqual(updated, [config])
            self.assertEqual(
                steam_launch_options([root])["221640"],
                "gamescope --display-index 0 -f -- %command%",
            )
            self.assertIn('"LastPlayed" "1"', config.read_text(encoding="utf-8"))
            set_steam_launch_options("221640", "-windowed", [root])
            self.assertEqual(steam_launch_options([root])["221640"], "-windowed")

    def test_steam_config_write_is_atomic_and_preserves_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "steam"
            config = root / "userdata/123/config/localconfig.vdf"
            config.parent.mkdir(parents=True)
            config.write_text(
                '"UserLocalConfigStore"\n{\n\t"apps"\n\t{\n\t\t"221640"\n'
                '\t\t{\n\t\t\t"LastPlayed" "1"\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )
            config.chmod(0o600)
            self.assertEqual(set_steam_launch_options("221640", "-windowed", [root]), [config])
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(config.parent.glob(".localconfig.vdf.*")), [])

    def test_single_line_vdf_app_block_is_not_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "steam"
            config = root / "userdata/123/config/localconfig.vdf"
            config.parent.mkdir(parents=True)
            original = '"UserLocalConfigStore" { "apps" { "221640" { "LastPlayed" "1" } } }\n'
            config.write_text(original, encoding="utf-8")
            self.assertEqual(set_steam_launch_options("221640", "-windowed", [root]), [])
            self.assertEqual(config.read_text(encoding="utf-8"), original)


class TestGameConfigFields(unittest.TestCase):
    def test_cli_edit_normalizes_boolean_wrapper_and_command_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            store = Store(paths)
            store.add_game(make_game("Game", exe="/game.exe"))
            ctx = SimpleNamespace(store=store, emit=lambda data, message: None)
            args = SimpleNamespace(
                action="edit",
                id="game",
                values=[
                    "launch_via_steam=false",
                    "installed=false",
                    "protontricks=true",
                    'wrappers={"gamescope":"false","gamemode":true}',
                    'env={"DXVK_HUD":"1"}',
                    "launch_command=lutris rungameid 12",
                    "gamescope_args=-f -- %command%",
                ],
            )
            cmd_games(args, ctx)
            game = store.get_game("game")
            self.assertIs(game["launch_via_steam"], False)
            self.assertIs(game["installed"], False)
            self.assertIs(game["use_protontricks"], True)
            self.assertIs(game["wrappers"]["gamescope"], False)
            self.assertIs(game["wrappers"]["gamemode"], True)
            self.assertEqual(game["env"], {"DXVK_HUD": "1"})
            self.assertEqual(game["launch_command"], ["lutris", "rungameid", "12"])
            self.assertEqual(game["gamescope_args"], "-f -- %command%")

    def test_cli_edit_rejects_bad_boolean_and_object_values(self):
        with self.assertRaisesRegex(EWTError, "true or false"):
            parse_game_edits(["launch_via_steam=maybe"])
        with self.assertRaisesRegex(EWTError, "JSON object"):
            parse_game_edits(["wrappers=[1]"])

    def test_controller_metadata_round_trip_and_validation(self):
        game = make_game("Game", exe="/game.exe", controller={
            "profile": "DualSense community",
            "backend": "steam-input",
            "notes": "Configure in Steam Input",
        })
        values = game_config_values(game)
        self.assertEqual(values["controller_profile"], "DualSense community")
        self.assertEqual(values["controller_backend"], "steam-input")
        self.assertEqual(values["controller_notes"], "Configure in Steam Input")
        self.assertEqual(build_game_changes(values, game)["controller"], game["controller"])

        self.assertEqual(parse_controller({"backend": "default"}), {})
        self.assertEqual(
            parse_game_edits(["controller=Use Xbox layout"])["controller"],
            {"notes": "Use Xbox layout"},
        )
        with self.assertRaisesRegex(EWTError, "backend"):
            parse_game_edits(['controller={"backend":"joystick"}'])

        values["controller_profile"] = ""
        values["controller_backend"] = "default"
        values["controller_notes"] = ""
        self.assertIsNone(build_game_changes(values, game)["controller"])

    def test_gui_values_round_trip_all_config_fields(self):
        game = make_game(
            "Game",
            exe="/game.exe",
            prefix_id="game-prefix",
            launch_via_steam=True,
            use_protontricks=True,
            steam_appid="221640",
            launch_command=["lutris", "rungameid", "7"],
            wrappers={"gamemode": False, "gamescope": True, "mangohud": True},
            gamescope_args="-f -- %command%",
            env={"APP_WANTS_FLATSCREEN": "false"},
            waydroid_package="com.example.game",
            lepton_context="game-context",
            umu_gameid="9",
            cover="/cover.png",
            source="lutris",
            notes="Handoff entry",
            controller={"profile": "Community profile", "backend": "gamescope"},
        )
        values = game_config_values(game)
        self.assertIs(values["protontricks"], True)
        self.assertEqual(values["wrapper_gamescope"], "on")
        self.assertEqual(values["env"], "APP_WANTS_FLATSCREEN=false")
        values["launch_via_steam"] = False
        values["wrapper_gamescope"] = "off"
        values["env"] = "APP_WANTS_FLATSCREEN=false\nDXVK_HUD=1"
        changes = build_game_changes(values, game)
        self.assertIs(changes["launch_via_steam"], False)
        self.assertIs(changes["use_protontricks"], True)
        self.assertEqual(changes["prefix_id"], "game-prefix")
        self.assertEqual(changes["steam_appid"], "221640")
        self.assertEqual(changes["launch_command"], ["lutris", "rungameid", "7"])
        self.assertEqual(changes["wrappers"], {
            "gamemode": False,
            "gamescope": False,
            "mangohud": True,
        })
        self.assertEqual(changes["gamescope_args"], "-f -- %command%")
        self.assertEqual(changes["env"], {
            "APP_WANTS_FLATSCREEN": "false",
            "DXVK_HUD": "1",
        })
        self.assertEqual(changes["waydroid_package"], "com.example.game")
        self.assertEqual(changes["lepton_context"], "game-context")
        self.assertEqual(changes["umu_gameid"], "9")
        self.assertEqual(changes["cover"], "/cover.png")
        self.assertEqual(changes["source"], "lutris")
        self.assertEqual(changes["notes"], "Handoff entry")
        self.assertEqual(changes["controller"], game["controller"])

    def test_gui_global_wrapper_setting_removes_only_that_override(self):
        game = make_game("Game", exe="/game.exe", wrappers={"gamescope": True, "mangohud": False})
        values = game_config_values(game)
        values["wrapper_gamescope"] = "default"
        changes = build_game_changes(values, game)
        self.assertEqual(changes["wrappers"], {"mangohud": False})

    def test_gui_environment_editor_rejects_invalid_lines(self):
        with self.assertRaisesRegex(EWTError, "KEY=value"):
            parse_env_text("DXVK_HUD")


class TestGameEditorFields(unittest.TestCase):
    def test_steam_fields_are_hidden_for_plain_wine_games(self):
        fields = relevant_game_fields(
            {"source": "scan", "prefix_id": "wine-prefix"}, "wine"
        )
        self.assertIn("prefix_id", fields)
        self.assertNotIn("steam_appid", fields)
        self.assertNotIn("launch_via_steam", fields)
        self.assertNotIn("protontricks", fields)
        self.assertNotIn("protontricks_verbs", fields)
        self.assertFalse(is_steam_game({"source": "scan"}, "wine"))

    def test_steam_import_shows_app_id_but_not_prefix(self):
        game = {"source": "steam", "steam_appid": "221640"}
        fields = relevant_game_fields(game, "steam")
        self.assertIn("steam_appid", fields)
        self.assertIn("launch_via_steam", fields)
        self.assertNotIn("prefix_id", fields)

    def test_proton_game_gets_prefix_app_id_and_protontricks(self):
        game = {"source": "steam", "steam_appid": "221640"}
        fields = relevant_game_fields(game, "proton")
        self.assertIn("prefix_id", fields)
        self.assertIn("steam_appid", fields)
        self.assertIn("umu_gameid", fields)
        self.assertIn("protontricks", fields)
        self.assertIn("protontricks_verbs", fields)
        self.assertTrue(is_steam_game({"source": "scan"}, "proton"))

    def test_runner_specific_fields_are_isolated(self):
        self.assertIn("core_id", relevant_game_fields({}, "retroarch"))
        self.assertNotIn("prefix_id", relevant_game_fields({}, "retroarch"))
        self.assertIn("waydroid_package", relevant_game_fields({}, "waydroid"))
        self.assertIn("lepton_context", relevant_game_fields({}, "lepton"))
        self.assertIn("launch_command", relevant_game_fields(
            {"launch_command": ["lutris", "rungameid", "7"]}, "wine"
        ))

    def test_controller_field_tracks_gamescope_relevance(self):
        self.assertIn("controller", relevant_game_fields({}, "wine"))
        self.assertIn("controller", relevant_game_fields({"steam_appid": "221640"}, "steam"))
        self.assertNotIn("controller", relevant_game_fields({}, "waydroid"))


class TestPathsMigration(unittest.TestCase):
    def test_legacy_xdg_directories_are_migrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_config = root / "config/elowiinetool"
            old_config.mkdir(parents=True)
            (old_config / "settings.json").write_text("{}", encoding="utf-8")
            old_data = root / "data/elowiinetool"
            old_data.mkdir(parents=True)
            (old_data / "state.json").write_text("{}", encoding="utf-8")

            with patch.dict(os.environ, {
                "XDG_CONFIG_HOME": str(root / "config"),
                "XDG_DATA_HOME": str(root / "data"),
            }):
                paths = Paths.discover()

            self.assertEqual(paths.config, root / "config/elowinetool")
            self.assertEqual(paths.data, root / "data/elowinetool")
            self.assertTrue((paths.config / "settings.json").is_file())
            self.assertTrue((paths.data / "state.json").is_file())
            self.assertFalse(old_config.exists())
            self.assertFalse(old_data.exists())

    def test_legacy_migration_keeps_symlinks_and_conflicting_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_root = root / "config"
            legacy = config_root / "elowiinetool"
            target = config_root / "elowinetool"
            external = root / "prefixes"
            external.mkdir(parents=True)
            (external / "marker").write_text("keep", encoding="utf-8")
            legacy.mkdir(parents=True)
            (legacy / "prefixes").symlink_to(external, target_is_directory=True)
            (legacy / "settings.json").write_text('{"enabled": false}', encoding="utf-8")
            target.mkdir()
            (target / "settings.json").write_text('{"enabled": true}', encoding="utf-8")

            _migrate_legacy(config_root)

            self.assertTrue((target / "prefixes").is_symlink())
            self.assertEqual((target / "prefixes" / "marker").read_text(encoding="utf-8"), "keep")
            self.assertEqual((target / "settings.json").read_text(encoding="utf-8"), '{"enabled": true}')
            self.assertTrue(legacy.is_dir())
            self.assertEqual((legacy / "settings.json").read_text(encoding="utf-8"), '{"enabled": false}')


class TestCovers(unittest.TestCase):
    def test_steam_local_library_cache_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cache = home / ".local/share/Steam/appcache/librarycache"
            cache.mkdir(parents=True)
            image = cache / "221640_library_600x900.jpg"
            image.write_bytes(b"\xff\xd8fake")
            game = {
                "id": "super-hexagon", "name": "Super Hexagon",
                "source": "steam", "steam_appid": "221640",
            }
            with patch.dict(os.environ, {"HOME": str(home)}):
                found = cover_path(game, Paths(home / "config", home / "data"))
            self.assertEqual(found, image)

    def test_lutris_packart_matches_game_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            art = home / ".cache/lutris/ea_app/packArt/need-for-speed-unbound.jpg"
            art.parent.mkdir(parents=True)
            art.write_bytes(b"\xff\xd8fake")
            game = {
                "id": "need-for-speed-unbound", "name": "Need for Speed Unbound",
                "source": "lutris",
            }
            with patch.dict(os.environ, {"HOME": str(home)}):
                found = cover_path(game, Paths(home / "config", home / "data"))
            self.assertEqual(found, art)

    def test_ensure_cover_downloads_and_caches_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = Paths(home / "config", home / "data")
            game = {
                "id": "super-hexagon", "name": "Super Hexagon",
                "source": "steam", "steam_appid": "221640",
            }

            def fake_download(_url: str, destination: Path) -> bool:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(b"\xff\xd8fake")
                return True

            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.covers._download", side_effect=fake_download
            ) as download:
                first = ensure_cover(game, paths)
                second = ensure_cover(game, paths)
            expected = paths.data / "covers" / "super-hexagon.jpg"
            self.assertEqual(first, expected)
            self.assertEqual(second, expected)
            self.assertEqual(download.call_count, 1)
            self.assertEqual(expected.read_bytes(), b"\xff\xd8fake")

    def test_ensure_cover_remembers_failed_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = Paths(home / "config", home / "data")
            game = {
                "id": "super-hexagon", "name": "Super Hexagon",
                "source": "steam", "steam_appid": "221640",
            }
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.covers._download", return_value=False
            ) as download:
                self.assertIsNone(ensure_cover(game, paths))
                self.assertIsNone(ensure_cover(game, paths))
            self.assertEqual(download.call_count, 2)  # cover art, then header fallback
            self.assertTrue((paths.data / "covers" / "super-hexagon.missing").is_file())

    def test_minecraft_cover_url_mapping(self):
        self.assertEqual(
            _minecraft_cover_url({"source": "minecraft", "name": "Minecraft Bedrock 1.26"}),
            "https://cdn.thegamesdb.net/images/original/boxart/front/50424-1.jpg",
        )
        self.assertEqual(
            _minecraft_cover_url({"source": "minecraft", "name": "Minecraft Java 26.4-pre-1"}),
            "https://cdn.thegamesdb.net/images/original/boxart/front/320-1.jpg",
        )
        self.assertIsNone(_minecraft_cover_url({"source": "steam", "name": "Minecraft"}))

    def test_ensure_cover_downloads_minecraft_boxart(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = Paths(home / "config", home / "data")
            game = {
                "id": "minecraft-java-26-3", "name": "Minecraft Java 26.3",
                "source": "minecraft",
            }

            def fake_download(url: str, destination: Path) -> bool:
                self.assertEqual(
                    url, "https://cdn.thegamesdb.net/images/original/boxart/front/320-1.jpg"
                )
                destination.write_bytes(b"\xff\xd8fake")
                return True

            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.covers._download", side_effect=fake_download
            ) as download:
                found = ensure_cover(game, paths)
            self.assertEqual(found, paths.data / "covers" / "minecraft-java-26-3.jpg")
            self.assertEqual(download.call_count, 1)

    def test_apk_splash_cover_is_extracted_and_cached(self):
        def png(width: int, height: int, color: int) -> bytes:
            import gi

            gi.require_version("GdkPixbuf", "2.0")
            from gi.repository import GdkPixbuf

            pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, width, height)
            pixbuf.fill(color)
            ok, data = pixbuf.save_to_bufferv("png", [], [])
            self.assertTrue(ok)
            return bytes(data)

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = Paths(home / "config", home / "data")
            apk = home / "Euclidea.apk"
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr(
                    "res/drawable-xxhdpi-v4/splash_bg.png", png(200, 300, 0xFF0000FF)
                )
                archive.writestr(
                    "res/drawable-xxhdpi-v4/splash_logo.png", png(100, 50, 0xFF00FF00)
                )
            game = {"id": "euclidea", "name": "Euclidea", "apk": str(apk)}
            destination = paths.data / "covers" / "euclidea.png"
            self.assertEqual(_apk_splash_cover(game, destination), destination)
            self.assertTrue(destination.read_bytes().startswith(b"\x89PNG"))

            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.covers._download", side_effect=AssertionError("no network")
            ):
                self.assertEqual(ensure_cover(game, paths), destination)

    def test_ensure_covers_maps_every_game_to_its_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = Paths(home / "config", home / "data")
            games = [{"id": "one", "name": "One"}, {"id": "two", "name": "Two"}]

            def fake_cover(game, target):
                destination = target.data / "covers" / f"{game['id']}.jpg"
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(b"\xff\xd8fake")
                return destination

            clear_cover_caches()
            try:
                with patch.dict(os.environ, {"HOME": str(home)}), patch(
                    "elowinetool.covers.ensure_cover", side_effect=fake_cover
                ) as resolve:
                    results = ensure_covers(games, paths)
            finally:
                clear_cover_caches()
            self.assertEqual(resolve.call_count, 2)
            self.assertEqual(results["one"], paths.data / "covers/one.jpg")
            self.assertEqual(results["two"], paths.data / "covers/two.jpg")

    def test_apk_cover_failure_is_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            paths = Paths(home / "config", home / "data")
            game = {"id": "missing-apk", "name": "Missing", "apk": str(home / "Missing.apk")}
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.covers._apk_splash_cover", return_value=None
            ) as extract:
                self.assertIsNone(ensure_cover(game, paths))
                self.assertIsNone(ensure_cover(game, paths))
            self.assertEqual(extract.call_count, 1)
            self.assertTrue((paths.data / "covers/missing-apk.apk-missing").is_file())


class TestFixGeneration(unittest.TestCase):
    def test_curated_dll_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "DSOAL"
            folder.mkdir()
            recipe = generate_recipe(folder)
            self.assertEqual(recipe.id, "dsoal")
            self.assertEqual(recipe.name, "DSOAL")
            self.assertEqual(recipe.origin, "builtin")
            self.assertEqual(recipe.kind, "dll")
            self.assertTrue(recipe.enabled)
            self.assertEqual(recipe.target, "game")
            self.assertEqual({a["source"] for a in recipe.actions}, {
                "dsound.dll", "dsoal-aldrv.dll", "alsoft.ini",
            })
            self.assertTrue(all(a["destination"].startswith("{game_dir}/") for a in recipe.actions))

    def test_installer_needs_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "XNA Installer"
            folder.mkdir()
            recipe = generate_recipe(folder)
            self.assertEqual(recipe.id, "xna-installer")
            self.assertEqual(recipe.kind, "installer")
            self.assertFalse(recipe.enabled)
            self.assertFalse(recipe.reviewed)
            self.assertEqual(recipe.target, "prefix")
            self.assertEqual([a["type"] for a in recipe.actions], ["install"])

    def test_unsupported_folder_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            fixes = root / "fixes"
            (fixes / "Windows File Path Limit").mkdir(parents=True)
            (fixes / "DSOAL").mkdir()
            created, updated = scan_fixes_dir(fixes, paths)
            self.assertEqual((created, updated), (1, 0))
            self.assertEqual([r.id for r in load_recipes(paths)], ["dsoal"])
            with self.assertRaises(EWTError):
                generate_recipe(fixes / "Windows File Path Limit")

    def test_unsupported_generated_recipe_is_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            unsupported = FixRecipe(
                id="windows-file-path-limit", name="Windows File Path Limit",
                source="", origin="generated",
                actions=[{"type": "copy", "source": "x", "destination": "{game_dir}/x"}],
            )
            custom = FixRecipe(id="my-fix", name="My fix", source="", origin="custom")
            save_recipe(paths, unsupported)
            save_recipe(paths, custom)
            self.assertEqual([r.id for r in load_recipes(paths)], ["my-fix"])
            with self.assertRaises(EWTError):
                get_recipe(paths, "windows-file-path-limit")
            self.assertEqual(get_recipe(paths, "my-fix").name, "My fix")

    def test_scan_preserves_review_and_force_resets_curated_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            fixes = root / "fixes"
            (fixes / "DSOAL").mkdir(parents=True)

            self.assertEqual(scan_fixes_dir(fixes, paths), (1, 0))
            reviewed = get_recipe(paths, "dsoal")
            reviewed.enabled = False
            reviewed.reviewed = True
            save_recipe(paths, reviewed)

            self.assertEqual(scan_fixes_dir(fixes, paths), (0, 1))
            preserved = get_recipe(paths, "dsoal")
            self.assertFalse(preserved.enabled)
            self.assertTrue(preserved.reviewed)

            scan_fixes_dir(fixes, paths, force=True)
            forced = get_recipe(paths, "dsoal")
            self.assertTrue(forced.enabled)
            self.assertFalse(forced.reviewed)
            self.assertEqual(forced.origin, "builtin")


class TestFixSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "config", self.root / "data")
        self.settings = Settings(self.paths)
        self.store = Store(self.paths)
        self.runner = Runner(id="wine-test", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
        self.prefix_dir = self.root / "prefix"
        self.prefix_dir.mkdir()
        self.prefix = {
            "id": "prefix", "name": "Prefix", "path": str(self.prefix_dir), "arch": "win64",
        }
        self.fix_source = self.root / "fixes"
        self.fix_source.mkdir()
        (self.fix_source / "dsound.dll").write_bytes(b"new-dll")

    def tearDown(self):
        self.tmp.cleanup()

    def _recipe(self, destination: str, target: str = "prefix") -> FixRecipe:
        return FixRecipe(
            id="safe-copy", name="Safe copy", source=str(self.fix_source), target=target,
            actions=[{"type": "copy", "source": "dsound.dll", "destination": destination}],
        )

    def test_copy_fix_records_backup_and_revert_restores_it(self):
        destination = self.prefix_dir / "dsound.dll"
        destination.write_bytes(b"original-dll")
        record = apply_fix(
            self._recipe(str(destination)), None, self.prefix, self.runner,
            self.settings, self.paths, self.store, {}, log=lambda _: None,
        )
        self.assertTrue(record["complete"])
        self.assertEqual(destination.read_bytes(), b"new-dll")
        self.assertEqual(len(record["backups"]), 1)

        destination.write_bytes(b"changed-dll")
        revert_fix(0, self.store, log=lambda _: None)
        self.assertEqual(destination.read_bytes(), b"original-dll")
        self.assertEqual(self.store.applications(), [])

    def test_unresolved_placeholder_marks_partial_application(self):
        with self.assertRaisesRegex(EWTError, "Unresolved fix placeholder"):
            apply_fix(
                self._recipe("{unknown}/dsound.dll"), None, self.prefix, self.runner,
                self.settings, self.paths, self.store, {}, log=lambda _: None,
            )
        applications = self.store.applications()
        self.assertEqual(len(applications), 1)
        self.assertTrue(applications[0]["incomplete"])
        self.assertNotIn("complete", applications[0])

    def test_copy_fix_rejects_destination_outside_target(self):
        outside = self.root / "outside/dsound.dll"
        game = {"id": "game", "name": "Game", "exe": str(self.root / "game/game.exe")}
        with self.assertRaisesRegex(EWTError, "Unsafe fix destination"):
            apply_fix(
                self._recipe(str(outside), target="game"), game, None, self.runner,
                self.settings, self.paths, self.store, {}, log=lambda _: None,
            )
        self.assertFalse(outside.exists())


class TestLauncher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "config", self.root / "data")
        self.settings = Settings(self.paths)
        self.wine = Runner(id="wine-test", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
        self.proton = Runner(
            id="proton-test", name="Proton", type="proton", binary=Path("/proton/proton"),
            directory=Path("/proton"),
        )
        self.retro = Runner(
            id="retroarch-test", name="RetroArch", type="retroarch", binary=Path("/usr/bin/retroarch"),
            cores=[{"id": "mesen", "name": "Mesen", "system": "NES", "path": "/usr/lib/libretro/mesen_libretro.so"}],
        )
        self.steam = Runner(id="steam-client", name="Steam client", type="steam", binary=Path("/usr/bin/steam"))
        self.native = Runner(id="native-linux", name="Native Linux", type="native", binary=Path("/usr/bin/env"))
        self.lepton = Runner(
            id="lepton-test", name="Lepton", type="lepton", binary=Path("/lepton/lepton"),
            directory=Path("/lepton"),
        )
        self.waydroid = Runner(
            id="waydroid-test", name="Waydroid", type="waydroid", binary=Path("/usr/bin/waydroid"),
        )
        self.exe = self.root / "Game.exe"
        self.exe.write_bytes(b"exe")
        self.tools = {"retroarch": "/usr/bin/retroarch"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_wine_command(self):
        game = {"name": "Game", "exe": str(self.exe), "args": "-windowed", "env": {}}
        argv, env, cwd = build_game_command(game, self.wine, None, self.settings, self.tools)
        self.assertEqual(argv[:2], ["/usr/bin/wine", str(self.exe)])
        self.assertEqual(argv[2:], ["-windowed"])
        self.assertEqual(env["WINEDEBUG"], "-all")
        self.assertEqual(cwd, str(self.exe.parent))

    def test_controller_metadata_is_advisory_only(self):
        base = {"name": "Game", "exe": str(self.exe), "args": "", "env": {}}
        decorated = dict(base, controller={
            "profile": "DualSense community",
            "backend": "steam-input",
            "notes": "Set up in Steam Input",
        })
        self.assertEqual(
            build_game_command(base, self.wine, None, self.settings, self.tools),
            build_game_command(decorated, self.wine, None, self.settings, self.tools),
        )
        summary = describe_controller_handoff(
            decorated, self.settings, "gamescope -f %command% --windowed",
        )
        self.assertTrue(summary["read_only"])
        self.assertEqual(summary["profile"], "DualSense community")
        self.assertEqual(summary["backend"], "steam-input")
        self.assertFalse(summary["gamescope_enabled"])
        self.assertEqual(summary["steam_launch_options"], "--windowed")

    def test_metadata_only_game_cannot_be_launched(self):
        game = make_game("Installer notes", metadata_only=True)
        with self.assertRaisesRegex(EWTError, "metadata-only"):
            build_game_command(game, self.wine, None, self.settings, self.tools)

    def test_proton_command_and_env(self):
        game = {"name": "Game", "exe": str(self.exe), "args": "", "steam_appid": "123", "env": {}}
        prefix = {"id": "p", "name": "p", "path": str(self.root / "prefix"), "arch": "win64"}
        argv, env, _ = build_game_command(game, self.proton, prefix, self.settings, self.tools)
        self.assertEqual(argv, ["/proton/proton", "run", str(self.exe)])
        self.assertEqual(env["STEAM_COMPAT_DATA_PATH"], prefix["path"])
        self.assertEqual(env["STEAM_COMPAT_APP_ID"], "123")
        self.assertIn("STEAM_COMPAT_INSTALL_PATH", env)

    def test_protontricks_launch_command_bypasses_managed_prefix(self):
        game = {
            "name": "Game", "exe": str(self.exe), "args": '--windowed "safe args"',
            "steam_appid": "221640", "use_protontricks": True, "env": {},
        }
        prefix = {"id": "p", "name": "p", "path": str(self.root / "prefix"), "arch": "win64"}
        tools = {**self.tools, "protontricks-launch": "/usr/bin/protontricks-launch"}
        argv, env, _ = build_game_command(game, self.proton, prefix, self.settings, tools)
        self.assertEqual(
            argv,
            ["/usr/bin/protontricks-launch", "--appid", "221640", str(self.exe), "--windowed", "safe args"],
        )
        self.assertNotIn("WINEPREFIX", env)
        self.assertNotIn("STEAM_COMPAT_DATA_PATH", env)
        self.assertEqual(env["SteamAppId"], "221640")

    def test_protontricks_cannot_combine_with_steam_handoff(self):
        game = {
            "name": "Game", "exe": str(self.exe), "steam_appid": "221640",
            "use_protontricks": True, "launch_via_steam": True, "env": {},
        }
        tools = {**self.tools, "protontricks-launch": "/usr/bin/protontricks-launch"}
        with self.assertRaisesRegex(EWTError, "cannot be combined"):
            build_game_command(game, self.proton, None, self.settings, tools)

    def test_retroarch_command(self):
        game = {"name": "Game", "rom": str(self.exe), "core_id": "mesen", "args": "", "env": {}}
        argv, _, _ = build_game_command(game, self.retro, None, self.settings, self.tools)
        self.assertEqual(argv, ["/usr/bin/retroarch", "-L", "/usr/lib/libretro/mesen_libretro.so", str(self.exe)])

    def test_steam_command(self):
        game = {"name": "Super Hexagon", "steam_appid": "221640", "env": {}}
        argv, env, _ = build_game_command(game, self.steam, None, self.settings, self.tools)
        self.assertEqual(argv, ["/usr/bin/steam", "steam://rungameid/221640"])
        self.assertNotIn("WINEDEBUG", env)

    def test_steam_command_forwards_game_args(self):
        game = {"name": "Super Hexagon", "steam_appid": "221640", "args": '-windowed --foo "bar baz"', "env": {}}
        argv, _, _ = build_game_command(game, self.steam, None, self.settings, self.tools)
        self.assertEqual(argv, ["/usr/bin/steam", "-applaunch", "221640", "-windowed", "--foo", "bar baz"])

    def test_launch_via_steam_keeps_steam_handoff_with_proton_metadata(self):
        game = {
            "name": "Yume Nikki", "steam_appid": "650700", "exe": str(self.exe),
            "args": "--windowed", "env": {}, "launch_via_steam": True,
        }
        prefix = {"id": "yume", "name": "yume", "path": str(self.root / "compatdata/650700")}
        tools = {**self.tools, "steam": "/usr/bin/steam"}
        argv, _, _ = build_game_command(game, self.proton, prefix, self.settings, tools)
        self.assertEqual(
            argv, ["/usr/bin/steam", "-applaunch", "650700", "--windowed"]
        )

    def test_lepton_command_and_env(self):
        apk = self.root / "Euclidea.apk"
        apk.write_bytes(b"apk")
        game = {"name": "Euclidea", "apk": str(apk), "env": {}}
        prefix = {"id": "p", "name": "p", "path": str(self.root / "prefix")}
        with patch("elowinetool.launcher.os.uname", return_value=SimpleNamespace(machine="aarch64")):
            argv, env, cwd = build_game_command(game, self.lepton, prefix, self.settings, self.tools)
        self.assertEqual(argv, ["/lepton/lepton", "start", "euclidea"])
        self.assertEqual(env["APP_PATH"], str(apk))
        self.assertEqual(env["STEAM_COMPAT_INSTALL_PATH"], str(self.root))
        self.assertEqual(env["LEPTON_CONTEXT"], "euclidea")
        self.assertEqual(env["IS_PARENT"], "true")
        self.assertEqual("QEMU_LD_PREFIX" in env, False)
        self.assertEqual(env["APP_WANTS_FLATSCREEN"], "true")
        self.assertEqual(cwd, str(self.root))

    def test_lepton_game_env_can_disable_flatscreen(self):
        apk = self.root / "VrGame.apk"
        apk.write_bytes(b"apk")
        game = {"name": "Vr Game", "apk": str(apk), "env": {"APP_WANTS_FLATSCREEN": "false"}}
        with patch("elowinetool.launcher.os.uname", return_value=SimpleNamespace(machine="aarch64")):
            _, env, _ = build_game_command(game, self.lepton, None, self.settings, self.tools)
        self.assertEqual(env["APP_WANTS_FLATSCREEN"], "false")

    def test_lepton_rejected_on_x86_64(self):
        apk = self.root / "Euclidea.apk"
        apk.write_bytes(b"apk")
        game = {"name": "Euclidea", "apk": str(apk), "env": {}}
        with patch("elowinetool.launcher.os.uname", return_value=SimpleNamespace(machine="x86_64")):
            with self.assertRaisesRegex(EWTError, "aarch64-only"):
                build_game_command(game, self.lepton, None, self.settings, self.tools)

    def test_waydroid_command_and_env(self):
        apk = self.root / "Euclidea.apk"
        apk.write_bytes(b"apk")
        game = {
            "name": "Euclidea", "apk": str(apk), "args": "--windowed",
            "waydroid_package": "com.hil_hk.euclidea", "env": {},
        }
        argv, env, cwd = build_game_command(game, self.waydroid, None, self.settings, self.tools)
        self.assertEqual(argv, ["/usr/bin/waydroid", "app", "launch", "com.hil_hk.euclidea", "--windowed"])
        self.assertNotIn("WINEDEBUG", env)
        self.assertEqual(cwd, str(self.root))

    def test_gamescope_default_args_fullscreen_center_monitor(self):
        self.settings.set("preferences.gamescope", True)
        game = {"name": "Game", "exe": str(self.exe), "args": "", "env": {}}
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.wine, None, self.settings, tools)
        self.assertEqual(
            argv,
            ["/usr/bin/gamescope", "--display-index", "0", "-f", "--", "/usr/bin/wine", str(self.exe)],
        )

    def test_gamescope_args_accept_steam_launch_option(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "Game",
            "exe": str(self.exe),
            "args": "",
            "env": {},
            "gamescope_args": "gamescope --display-index 0 -f -- %command%",
        }
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.wine, None, self.settings, tools)
        self.assertEqual(argv[:5], ["/usr/bin/gamescope", "--display-index", "0", "-f", "--"])
        self.assertEqual(argv[5:], ["/usr/bin/wine", str(self.exe)])

    def test_gamescope_game_args_override_default(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "Game",
            "exe": str(self.exe),
            "args": "",
            "env": {},
            "gamescope_args": "-r 1920x1080 -- %command%",
        }
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.wine, None, self.settings, tools)
        self.assertEqual(
            argv,
            ["/usr/bin/gamescope", "-r", "1920x1080", "--", "/usr/bin/wine", str(self.exe)],
        )

    def test_gamescope_can_be_disabled_per_game(self):
        self.settings.set("preferences.gamescope", True)
        game = {"name": "Game", "exe": str(self.exe), "args": "", "env": {}, "wrappers": {"gamescope": False}}
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.wine, None, self.settings, tools)
        self.assertEqual(argv, ["/usr/bin/wine", str(self.exe)])

    def test_gamescope_legacy_string_false_is_not_truthy(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "Game", "exe": str(self.exe), "args": "", "env": {},
            "wrappers": {"gamescope": "false"},
        }
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.wine, None, self.settings, tools)
        self.assertEqual(argv, ["/usr/bin/wine", str(self.exe)])

    def test_gamescope_legacy_string_true_can_force_handoff(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "Euclidea",
            "waydroid_package": "com.hil_hk.euclidea",
            "env": {},
            "wrappers": {"gamescope": "true"},
        }
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.waydroid, None, self.settings, tools)
        self.assertEqual(argv[:5], ["/usr/bin/gamescope", "--display-index", "0", "-f", "--"])

    def test_gamescope_skips_waydroid_handoff_by_default(self):
        self.settings.set("preferences.gamescope", True)
        game = {"name": "Euclidea", "waydroid_package": "com.hil_hk.euclidea", "env": {}}
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.waydroid, None, self.settings, tools)
        self.assertEqual(argv, ["/usr/bin/waydroid", "app", "launch", "com.hil_hk.euclidea"])

    def test_gamescope_can_be_forced_on_waydroid_handoff(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "Euclidea",
            "waydroid_package": "com.hil_hk.euclidea",
            "env": {},
            "wrappers": {"gamescope": True},
        }
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.waydroid, None, self.settings, tools)
        self.assertEqual(
            argv,
            [
                "/usr/bin/gamescope", "--display-index", "0", "-f", "--",
                "/usr/bin/waydroid", "app", "launch", "com.hil_hk.euclidea",
            ],
        )

    def test_gamescope_skips_launcher_handoff_by_default(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "NFS Unbound",
            "exe": str(self.exe),
            "env": {},
            "launch_command": ["/usr/bin/lutris", "lutris:rungameid/2"],
        }
        tools = dict(self.tools, gamescope="/usr/bin/gamescope")
        argv, _, _ = build_game_command(game, self.native, None, self.settings, tools)
        self.assertEqual(argv, ["/usr/bin/lutris", "lutris:rungameid/2"])

    def test_expected_steam_launch_options_from_ewt_settings(self):
        self.settings.set("preferences.gamescope", True)
        game = {"name": "Game", "steam_appid": "221640", "env": {}}
        self.assertEqual(
            expected_steam_launch_options(game, self.settings, ""),
            "gamescope --display-index 0 -f -- %command%",
        )

    def test_expected_steam_launch_options_corrects_mismatch(self):
        self.settings.set("preferences.gamescope", True)
        game = {"name": "Game", "steam_appid": "221640", "env": {}}
        current = "gamescope --display-index 2 -- %command% -windowed"
        self.assertEqual(
            expected_steam_launch_options(game, self.settings, current),
            "gamescope --display-index 0 -f -- %command% -windowed",
        )

    def test_expected_steam_launch_options_can_remove_gamescope(self):
        game = {
            "name": "Game", "steam_appid": "221640", "env": {},
            "wrappers": {"gamescope": False},
        }
        self.settings.set("preferences.gamescope", True)
        self.assertEqual(
            expected_steam_launch_options(game, self.settings, "gamescope -f -- %command% -windowed"),
            "-windowed",
        )
        self.assertEqual(
            expected_steam_launch_options(game, self.settings, "-windowed"),
            "-windowed",
        )

    def test_expected_steam_launch_options_game_override(self):
        self.settings.set("preferences.gamescope", True)
        game = {
            "name": "Game", "steam_appid": "221640", "env": {},
            "gamescope_args": "gamescope -r 1920x1080 -- %command%",
        }
        self.assertEqual(
            expected_steam_launch_options(game, self.settings, ""),
            "gamescope -r 1920x1080 -- %command%",
        )

    def test_apk_package_id_from_manifest(self):
        apk = self.root / "Demo_1.0.apk"
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", '<manifest package="com.example.demo" />')
        self.assertEqual(apk_package_id(apk), "com.example.demo")

    def test_apk_package_id_filename_fallback(self):
        apk = self.root / "com.example.game_2.1.apk"
        apk.write_bytes(b"not a zip")
        self.assertEqual(apk_package_id(apk), "com.example.game")

    def test_native_command(self):
        binary = self.root / "SuperHexagon"
        binary.write_bytes(b"\x7fELF")
        game = {"name": "Super Hexagon", "exe": str(binary), "args": "--fullscreen", "env": {}}
        argv, _, cwd = build_game_command(game, self.native, None, self.settings, self.tools)
        self.assertEqual(argv, [str(binary), "--fullscreen"])
        self.assertEqual(cwd, str(self.root))

    def test_wine_flavor_commands(self):
        game = {"name": "Game", "exe": str(self.exe), "args": "", "env": {}}
        prefix = {"path": str(self.root / "prefix"), "arch": "win64"}
        for runner_type in ("caffe", "vaniglia", "lutris-wine"):
            with self.subTest(runner_type=runner_type):
                runner = Runner(
                    id=f"{runner_type}-test", name=runner_type, type=runner_type,
                    binary=Path(f"/runners/{runner_type}/bin/wine"),
                    directory=Path(f"/runners/{runner_type}/bin"),
                )
                argv, env, cwd = build_game_command(game, runner, prefix, self.settings, self.tools)
                self.assertEqual(argv, [str(runner.binary), str(self.exe)])
                self.assertEqual(env["WINEPREFIX"], prefix["path"])
                self.assertEqual(cwd, str(self.exe.parent))

    def test_emulator_commands(self):
        game = {"name": "Game", "rom": str(self.exe), "args": "", "env": {}}
        for runner_type in ("dolphin", "ppsspp", "scummvm", "dosbox", "ruffle"):
            with self.subTest(runner_type=runner_type):
                runner = Runner(
                    id=f"{runner_type}-test", name=runner_type, type=runner_type,
                    binary=Path(f"/emulators/{runner_type}"),
                )
                argv, env, _ = build_game_command(game, runner, None, self.settings, self.tools)
                expected = [f"/emulators/{runner_type}"]
                if runner_type == "dolphin":
                    expected.append("-e")
                expected.append(str(self.exe))
                self.assertEqual(argv, expected)
                self.assertNotIn("WINEDEBUG", env)

    def test_browser_command(self):
        html = self.root / "Ball Bros Game.htm"
        html.write_text("<html></html>", encoding="utf-8")
        runner = Runner(
            id="browser-test", name="Chromium", type="browser",
            binary=Path("/usr/bin/chromium"),
        )
        game = {"name": "Ball Bros", "rom": str(html), "args": "", "env": {}}
        argv, env, cwd = build_game_command(game, runner, None, self.settings, self.tools)
        self.assertEqual(
            argv,
            ["/usr/bin/chromium", f"--app={html.resolve().as_uri()}"],
        )
        self.assertEqual(cwd, str(self.root))
        self.assertNotIn("WINEDEBUG", env)

    def test_steam_tool_commands(self):
        game = {
            "name": "Game", "exe": str(self.exe), "steam_appid": "221640",
            "args": "-windowed", "env": {},
        }
        expected = {
            "luxtorpeda": ["/tools/luxtorpeda", "run", str(self.exe), "-windowed"],
            "steamtinkerlaunch": [
                "/tools/steamtinkerlaunch", "play", "221640", str(self.exe), "-windowed",
            ],
        }
        with patch("elowinetool.launcher.find_steam_roots", return_value=[Path("/steam")]):
            for runner_type, argv_expected in expected.items():
                with self.subTest(runner_type=runner_type):
                    runner = Runner(
                        id=f"{runner_type}-test", name=runner_type, type=runner_type,
                        binary=Path(f"/tools/{runner_type}"),
                    )
                    argv, env, cwd = build_game_command(game, runner, None, self.settings, self.tools)
                    self.assertEqual(argv, argv_expected)
                    self.assertEqual(env["SteamAppId"], "221640")
                    self.assertEqual(
                        env["STEAM_COMPAT_DATA_PATH"],
                        "/steam/steamapps/compatdata/221640",
                    )
                    self.assertNotIn("LUX_PWD", env)
                    self.assertEqual(cwd, str(self.root))

    def test_steam_tool_appid_requirements(self):
        runner = Runner(
            id="stl-test", name="STL", type="steamtinkerlaunch", binary=Path("/tools/stl"),
        )
        game = {"name": "Steam Game", "steam_appid": "221640", "env": {}}
        argv, _, _ = build_game_command(game, runner, None, self.settings, self.tools)
        self.assertEqual(argv, ["/tools/stl", "play", "221640"])

        lux = Runner(id="lux-test", name="Lux", type="luxtorpeda", binary=Path("/tools/lux"))
        with self.assertRaises(EWTError):
            build_game_command(game, lux, None, self.settings, self.tools)

    def test_prefix_paths_proton(self):
        root = self.root / "compat"
        (root / "pfx" / "drive_c" / "windows" / "system32").mkdir(parents=True)
        prefix = {"path": str(root), "arch": "win64"}
        self.assertTrue(prefix_paths(prefix)["system32"].is_dir())
        self.assertEqual(prefix_paths(prefix)["prefix"].name, "pfx")

    def test_runner_env_game_override(self):
        game = {"name": "Game", "exe": str(self.exe), "env": {"DXVK_HUD": "fps"}}
        env = runner_env(self.wine, None, game, self.settings)
        self.assertEqual(env["DXVK_HUD"], "fps")

    def test_core_names_known(self):
        self.assertIn("mesen", CORE_NAMES)
        self.assertEqual(CORE_NAMES["pcsx2"][0], "LRPS2")


@unittest.skipIf(game_row is None, f"PyGObject unavailable: {GUI_IMPORT_ERROR}")
class TestGuiGameRow(unittest.TestCase):
    def test_first_column_is_game_id(self):
        game = {
            "id": "super-hexagon", "name": "Super Hexagon",
            "runner_id": "steam-client", "exe": "/games/SuperHexagon",
            "source": "steam",
        }
        runner = Runner(id="steam-client", name="Steam client", type="steam", binary=Path("/usr/bin/steam"))
        row = game_row(game, runner)
        self.assertEqual(row[0], "super-hexagon")
        self.assertEqual(row[1], "Super Hexagon")
        self.assertEqual(row[2], "Steam client")
        self.assertEqual(len(row), 7)
        self.assertEqual(row[6], "Installed")


@unittest.skipIf(game_row is None, f"PyGObject unavailable: {GUI_IMPORT_ERROR}")
class TestGuiHelp(unittest.TestCase):
    def test_shared_help_entries_have_text(self):
        self.assertTrue(HELP)
        for key, text in HELP.items():
            with self.subTest(key=key):
                self.assertIsInstance(text, str)
                self.assertTrue(text.strip())

    def test_relevant_game_fields_have_descriptions(self):
        fields: set[str] = set()
        for runner_type in (
            "wine", "proton", "steam", "retroarch", "waydroid", "lepton", "native",
        ):
            fields.update(relevant_game_fields({}, runner_type))
        fields.update(relevant_game_fields(
            {"launch_command": "lutris rungameid 1"}, "native",
        ))
        self.assertTrue(fields)
        self.assertFalse(fields.difference(GAME_FIELD_HELP))


@unittest.skipIf(GuiApp is None, f"PyGObject unavailable: {GUI_IMPORT_ERROR}")
class TestGuiImportRefresh(unittest.TestCase):
    def test_installed_steam_import_refreshes_all_affected_views(self):
        refreshes: list[Any] = []

        class FakeApp:
            ctx = SimpleNamespace(store=object(), settings=object(), runners=object())
            GLib = SimpleNamespace(idle_add=refreshes.append)
            refresh_games = Mock(name="refresh_games")
            refresh_home = Mock(name="refresh_home")
            refresh_dependencies = Mock(name="refresh_dependencies")

            def log(self, message):
                return None

            def async_task(self, func, done=None):
                result = func()
                if done:
                    done(result)

        app = FakeApp()
        with patch("elowinetool.gui.import_steam", return_value=(2, 1)) as importer:
            GuiApp.on_import_steam(app)
        importer.assert_called_once_with(app.ctx.store, app.ctx.settings, app.ctx.runners)
        self.assertEqual(
            refreshes,
            [app.refresh_games, app.refresh_home, app.refresh_dependencies],
        )

    def test_refresh_dependencies_populates_read_only_store(self):
        entry = SteamDependency(
            appid="228980", name="Steamworks Common Redistributables",
            kind="Redistributable", path=Path("/steamapps/common/Steamworks Common Redistributables"),
        )
        store = Mock()
        app = SimpleNamespace(
            dependencies=[], dependencies_store=store,
            async_task=lambda func, done=None: done(func()) if done else func(),
        )
        with patch("elowinetool.gui.discover_steam_dependencies", return_value=[entry]):
            GuiApp.refresh_dependencies(app)
        store.clear.assert_called_once_with()
        self.assertEqual(app.dependencies, [entry])
        store.append.assert_called_once_with([
            f"228980|{entry.path}", "228980", entry.name, "Redistributable",
            entry.status, str(entry.path),
        ])

    def test_gui_views_hide_existing_dependency_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            games = {
                "game": make_game("Game", runner_id="proton-test", steam_appid="650700"),
                "dependency": make_game(
                    "Steamworks Common Redistributables", runner_id="steam-client",
                    steam_appid="228980",
                ),
            }
            games_store = Mock()
            home_store = Mock()
            app = SimpleNamespace(
                ctx=SimpleNamespace(
                    store=SimpleNamespace(games=lambda: games),
                    paths=paths,
                    runners=[],
                ),
                games_store=games_store,
                home_store=home_store,
                games_installed_filter=Mock(get_active=lambda: False),
                home_installed_filter=Mock(get_active=lambda: False),
                home_placeholder=object(),
                _cover_pixbuf=lambda _path: None,
                async_task=lambda _func, _done=None: None,
            )
            GuiApp.refresh_games(app)
            games_store.append.assert_called_once()
            self.assertEqual(games_store.append.call_args.args[0][1], "Game")
            GuiApp.refresh_home(app)
            home_store.append.assert_called_once()
            self.assertEqual(home_store.append.call_args.args[0][1], "Game")


@unittest.skipIf(GuiApp is None, f"PyGObject unavailable: {GUI_IMPORT_ERROR}")
class TestGuiParity(unittest.TestCase):
    def test_known_config_import_requires_confirmation(self):
        config = {
            "id": "cfg", "name": "Config", "launcher": "lutris",
            "match": {"names": ["Game"]}, "settings": {"dxvk": True},
        }
        app = SimpleNamespace(
            ctx=SimpleNamespace(
                store=Mock(), paths=SimpleNamespace(state_file=Path("/tmp/state.json")),
            ),
            _ask_file=Mock(return_value=Path("/tmp/known.json")),
            confirm_changes=Mock(return_value=False),
            show_error=Mock(), show_info=Mock(), log=Mock(),
            refresh_known_configs=Mock(),
        )
        with patch("elowinetool.gui.read_known_config", return_value=config), \
                patch("elowinetool.gui.describe_import", return_value="preview"), \
                patch("elowinetool.gui.import_known_config") as importer:
            GuiApp.on_import_known_config(app)
        app.confirm_changes.assert_called_once_with("preview")
        importer.assert_not_called()

    def test_known_config_apply_previews_and_requires_confirmation(self):
        config = {
            "id": "cfg", "name": "Config", "launcher": "lutris",
            "match": {"names": ["Game"]}, "settings": {"dxvk": True},
        }
        change = SimpleNamespace(changed=True)
        app = SimpleNamespace(
            ctx=SimpleNamespace(
                store=SimpleNamespace(get_known_config=Mock(return_value=config)),
            ),
            _selected_known_config=lambda: ("cfg", config),
            confirm_changes=Mock(return_value=False),
            show_info=Mock(), show_error=Mock(), log=Mock(),
        )
        with patch("elowinetool.gui.resolve_targets", return_value=[]), \
                patch("elowinetool.gui.build_changes", return_value=[change]), \
                patch("elowinetool.gui.apply_preview", return_value="preview"), \
                patch("elowinetool.gui.steam_is_running", return_value=False), \
                patch("elowinetool.gui.apply_known_config") as applier:
            GuiApp.on_apply_known_config(app)
        app.confirm_changes.assert_called_once_with("preview")
        applier.assert_not_called()

    def test_known_config_remove_backs_up_state(self):
        config = {"id": "cfg", "name": "Config", "launcher": "lutris"}
        store = Mock()
        store.get_known_config.return_value = config
        app = SimpleNamespace(
            ctx=SimpleNamespace(
                store=store, paths=SimpleNamespace(state_file=Path("/tmp/state.json")),
            ),
            _selected_known_config=lambda: ("cfg", config),
            confirm_changes=Mock(return_value=True),
            show_error=Mock(), show_info=Mock(), log=Mock(),
            refresh_known_configs=Mock(),
        )
        with patch("elowinetool.gui.backup_if_exists", return_value=None), \
                patch("elowinetool.gui.describe_known_config", return_value="config"):
            GuiApp.on_remove_known_config(app)
        store.remove_known_config.assert_called_once_with("cfg")
        self.assertIn("no prior state file", app.log.call_args.args[0])

    def test_fix_history_is_read_only(self):
        store = Mock()
        store.applications.return_value = [{
            "fix_name": "Wrapper fix", "game_id": "game", "applied_at": "now",
        }]
        app = SimpleNamespace(
            ctx=SimpleNamespace(store=store), show_info=Mock(), log=Mock(),
        )
        GuiApp.on_fix_history(app)
        self.assertIn("Wrapper fix", app.show_info.call_args.args[0])
        store.applications.assert_called_once_with()

    def test_minecraft_detection_does_not_import(self):
        entry = SimpleNamespace(
            id="java-1-21", edition="Java", version="1.21", source="Official",
            runner_id="native-linux", path=Path("/mc/1.21"),
        )
        app = SimpleNamespace(
            ctx=SimpleNamespace(settings=object(), runners=[]),
            async_task=lambda func, done=None: done(func()) if done else func(),
            show_info=Mock(), log=Mock(),
        )
        with patch("elowinetool.gui.detect_minecraft", return_value=[entry]), \
                patch("elowinetool.gui.import_minecraft") as importer:
            GuiApp.on_detect_minecraft(app)
        importer.assert_not_called()
        self.assertIn("java-1-21", app.show_info.call_args.args[0])
        self.assertIn("no library records added", app.log.call_args.args[0])

    def test_doctor_button_is_read_only(self):
        app = SimpleNamespace(
            ctx=object(), show_info=Mock(), show_error=Mock(), log=Mock(),
        )
        with patch("elowinetool.gui.build_doctor_report", return_value={"version": "0.4.0"}), \
                patch("elowinetool.gui.describe_doctor_report", return_value="doctor report"):
            GuiApp.on_doctor_report(app)
        self.assertEqual(app.show_info.call_args.args[0], "doctor report")
        self.assertIn("read-only", app.log.call_args.args[0])


@unittest.skipIf(GuiApp is None, f"PyGObject unavailable: {GUI_IMPORT_ERROR}")
class TestGuiShell(unittest.TestCase):
    def test_sidebar_selects_stack_page(self):
        stack = Mock()
        app = SimpleNamespace(
            sidebar_rows={"games": "row"}, sidebar_ids={"row": "games"},
            sidebar_list=Mock(), stack=stack, view_toggle=Mock(), log=Mock(),
            _update_view_toggle=Mock(),
        )
        GuiApp.select_page(app, "games")
        app.sidebar_list.select_row.assert_called_once_with("row")
        stack.set_visible_child_name.assert_called_once_with("games")
        app._update_view_toggle.assert_called_once_with()

    def test_sidebar_row_switch_is_guarded(self):
        stack = Mock()
        app = SimpleNamespace(
            sidebar_ids={"row": "fixes"}, stack=stack, log=Mock(),
            _update_view_toggle=Mock(),
        )
        GuiApp.on_sidebar_row_selected(app, None, None)
        GuiApp.on_sidebar_row_selected(app, None, "row")
        stack.set_visible_child_name.assert_called_once_with("fixes")
        app._update_view_toggle.assert_called_once_with()

    def test_view_toggle_switches_between_library_views(self):
        stack = Mock()
        stack.get_visible_child_name.return_value = "home"
        app = SimpleNamespace(stack=stack, log=Mock(), select_page=Mock())
        GuiApp.on_toggle_view(app)
        app.select_page.assert_called_once_with("games")
        app.select_page.reset_mock()
        stack.get_visible_child_name.return_value = "games"
        GuiApp.on_toggle_view(app)
        app.select_page.assert_called_once_with("home")

    def test_event_button_reads_struct_and_int(self):
        self.assertEqual(GuiApp._event_button(SimpleNamespace(button=3)), 3)
        self.assertEqual(
            GuiApp._event_button(SimpleNamespace(button=SimpleNamespace(button=3))), 3,
        )

    def test_game_tile_right_click_uses_game_menu(self):
        event = SimpleNamespace(button=3, time=0, type=object())
        app = SimpleNamespace(
            home_flow=None,
            Gdk=SimpleNamespace(EventType=SimpleNamespace(_2BUTTON_PRESS=5)),
            _event_button=lambda value: value.button,
            _update_game_bar=Mock(), _game_context_menu=Mock(),
        )
        handled = GuiApp.on_game_tile_button_press(app, object(), event, "game-1")
        self.assertTrue(handled)
        app._update_game_bar.assert_called_once_with("game-1")
        app._game_context_menu.assert_called_once_with("game-1", event)

    def test_game_tile_double_click_launches(self):
        event = SimpleNamespace(button=1, time=0, type=5)
        app = SimpleNamespace(
            home_flow=None,
            Gdk=SimpleNamespace(EventType=SimpleNamespace(_2BUTTON_PRESS=5)),
            _event_button=lambda value: value.button,
            _update_game_bar=Mock(), _game_context_menu=Mock(),
            launch_game_id=Mock(),
        )
        handled = GuiApp.on_game_tile_button_press(app, object(), event, "game-1")
        self.assertTrue(handled)
        app.launch_game_id.assert_called_once_with("game-1")
        app._game_context_menu.assert_not_called()

    def test_game_list_right_click_uses_same_menu(self):
        event = SimpleNamespace(button=3, time=0, x=10, y=20)
        view = Mock()
        view.get_path_at_pos.return_value = ("path",)
        app = SimpleNamespace(
            selected=lambda _view: ["game-1"], _update_game_bar=Mock(),
            _event_button=lambda value: value.button, _game_context_menu=Mock(),
        )
        handled = GuiApp.on_games_button_press(app, view, event)
        self.assertTrue(handled)
        app._game_context_menu.assert_called_once_with("game-1", event)

    def test_search_filters_game_list(self):
        games = {
            "a": make_game("Alpha Game", runner_id="native-linux", steam_appid=None),
            "b": make_game("Other", runner_id="native-linux", steam_appid=None),
        }
        with tempfile.TemporaryDirectory() as tmp:
            app = SimpleNamespace(
                ctx=SimpleNamespace(
                    store=SimpleNamespace(games=lambda: games), runners=[],
                    paths=Paths(Path(tmp) / "config", Path(tmp) / "data"),
                ),
                games_store=Mock(),
                games_installed_filter=Mock(get_active=lambda: False),
                _search_text=lambda: "alpha",
                _game_matches_search=GuiApp._game_matches_search,
                async_task=lambda func, done=None: None,
            )
            GuiApp.refresh_games(app)
        app.games_store.append.assert_called_once()
        self.assertEqual(app.games_store.append.call_args.args[0][1], "Alpha Game")

    def test_search_matches_runner_and_source(self):
        game = {"name": "Game", "runner_id": "proton-ge", "source": "Steam"}
        self.assertTrue(GuiApp._game_matches_search(game, "proton"))
        self.assertTrue(GuiApp._game_matches_search(game, "steam"))
        self.assertFalse(GuiApp._game_matches_search(game, "bottle"))


class TestRunnerFlavors(unittest.TestCase):
    def test_wine_flavor_detection(self):
        discovery = Discovery(None, None)  # _wine_flavor is a pure helper
        self.assertEqual(discovery._wine_flavor("caffe-7.10"), ("caffe", "Caffe 7.10"))
        self.assertEqual(discovery._wine_flavor("vaniglia-6.18"), ("vaniglia", "Vaniglia 6.18"))
        self.assertEqual(discovery._wine_flavor("lutris-7.2-2"), ("lutris-wine", "Lutris Wine 7.2-2"))
        self.assertEqual(discovery._wine_flavor("custom-wine"), ("wine", "custom-wine"))

    def test_wine_version_uses_build_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "build/bin/wine"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "build/VERSION").write_text("Wine 10.0\n", encoding="utf-8")
            self.assertEqual(Discovery._wine_version(binary), "Wine 10.0")

    def test_globbed_proton_directory_is_expanded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "Proton Experimental"
            directory.mkdir()
            (directory / "proton").write_text("#!/bin/sh\n", encoding="utf-8")
            candidates = Discovery._expand_candidates(str(root / "Proton*"), "proton")
            self.assertEqual(candidates, [directory])

    def test_emulator_types_are_registered(self):
        for runner_type in ("dolphin", "ppsspp", "scummvm", "dosbox", "ruffle"):
            self.assertIn(runner_type, EMULATOR_TYPES)

    def test_steam_tool_types_are_registered(self):
        for runner_type in ("luxtorpeda", "steamtinkerlaunch"):
            self.assertIn(runner_type, STEAM_TOOL_TYPES)

    def test_wine_flavors_are_prefix_capable(self):
        for runner_type in ("caffe", "vaniglia", "lutris-wine", "wine"):
            self.assertIn(runner_type, WINE_TYPES)
            self.assertIn(runner_type, PREFIX_TYPES)
        self.assertIn("proton-ge", PREFIX_TYPES)


class TestRunnerCatalog(unittest.TestCase):
    def test_bundled_entries_are_uninstalled(self):
        entries = load_catalog()
        self.assertGreater(len(entries), 100)
        self.assertTrue(all(not entry.installed for entry in entries))
        self.assertTrue(all(not entry.enabled for entry in entries))
        self.assertTrue(all(entry.status == "uninstalled" for entry in entries))

    def test_catalog_marks_a_small_recommended_set(self):
        entries = load_catalog()
        recommended = [entry for entry in entries if entry.recommended]
        self.assertGreater(len(recommended), 0)
        self.assertLess(len(recommended), len(entries) // 5)
        ge_entries = [entry for entry in recommended if entry.type == "proton-ge"]
        self.assertEqual(len(ge_entries), 1)
        self.assertTrue(ge_entries[0].id.startswith("ge-proton11-"))

    def test_custom_proton_families_are_cataloged_and_recommended(self):
        entries = load_catalog()
        recommended = [entry for entry in entries if entry.recommended]
        for prefix in ("proton-cachyos-", "proton-em-", "dw-proton-"):
            family = [entry for entry in entries if entry.id.startswith(prefix)]
            self.assertTrue(family, prefix)
            self.assertTrue(all(entry.type == "proton" for entry in family))
            self.assertEqual(
                len([entry for entry in recommended if entry.id.startswith(prefix)]),
                1,
                prefix,
            )

    def test_custom_proton_variant_names_are_canonicalized(self):
        variants = [
            Runner(id="proton-chachyos-11", name="Proton ChachyOS 11", type="proton", binary=MISSING_BINARY),
            Runner(id="proton-em-10", name="Proton EM 10", type="proton", binary=MISSING_BINARY),
            Runner(id="dw-proton-11", name="DW Proton 11", type="proton", binary=MISSING_BINARY),
            Runner(id="dwproton-11", name="dwproton-11.0-17", type="proton", binary=MISSING_BINARY),
        ]
        self.assertEqual(
            [variant_key(runner) for runner in variants],
            ["cachyos", "proton-em", "dw-proton", "dw-proton"],
        )

    def test_catalog_generator_accepts_requested_family_names(self):
        import importlib.util

        script = Path(__file__).resolve().parent.parent / "tools/generate_runner_catalog.py"
        spec = importlib.util.spec_from_file_location("runner_catalog_generator", script)
        generator = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(generator)

        alias = generator.bottles_runner(
            "proton-chachyos-1.2", {"Category": "runners"}
        )
        self.assertIsNotNone(alias)
        self.assertEqual(alias["version"], "1.2")
        self.assertTrue(alias["id"].startswith("proton-cachyos-"))

        with patch.object(
            generator,
            "github_tags",
            return_value=["dwproton-11.0-17", "dwproton-11.0-wip-1"],
        ):
            entries = generator.upstream_entries()
        dw_entries = [entry for entry in entries if entry["id"].startswith("dw-proton-")]
        self.assertEqual([entry["version"] for entry in dw_entries], ["11.0-17"])

    def test_merge_keeps_installed_and_newest_recommended(self):
        installed = [Runner(
            id="caffe-7-10", name="Caffe 7.10", type="caffe",
            binary=Path("/runners/caffe/bin/wine"), version="wine-7.10",
        )]
        catalog = [
            Runner(id="caffe-6-23", name="Caffe 6.23", type="caffe",
                   binary=MISSING_BINARY, version="6.23", status="uninstalled"),
            Runner(id="caffe-10-0", name="Caffe 10.0", type="caffe",
                   binary=MISSING_BINARY, version="10.0", status="uninstalled"),
            Runner(id="browser-firefox", name="Firefox", type="browser",
                   binary=MISSING_BINARY, status="uninstalled"),
        ]
        merged = merge_catalog(installed, catalog)
        recommended = {runner.id for runner in merged if runner.recommended}
        self.assertEqual(recommended, {"caffe-10-0"})

    def test_runner_filters_combine(self):
        runners = [
            Runner(id="installed", name="Installed", type="wine", binary=Path("/wine"), recommended=True),
            Runner(id="recommended", name="Recommended", type="wine",
                   binary=MISSING_BINARY, status="uninstalled", recommended=True),
            Runner(id="older", name="Older", type="wine",
                   binary=MISSING_BINARY, status="uninstalled", recommended=False),
        ]
        self.assertEqual(
            [runner.id for runner in filter_runners(runners, installed_only=True)],
            ["installed"],
        )
        self.assertEqual(
            [runner.id for runner in filter_runners(runners, recommended_only=True)],
            ["installed", "recommended"],
        )
        self.assertEqual(
            [runner.id for runner in filter_runners(
                runners, installed_only=True, recommended_only=True
            )],
            ["installed"],
        )

    def test_cli_recommended_only_uses_the_shared_filter(self):
        runners = [
            Runner(id="current", name="Current", type="wine", binary=Path("/wine")),
            Runner(id="old", name="Old", type="wine", binary=MISSING_BINARY,
                   status="uninstalled", recommended=False),
        ]
        emitted: list[Any] = []
        ctx = SimpleNamespace(runners=runners, emit=lambda data, _text: emitted.append(data))
        cmd_runners(
            SimpleNamespace(
                action="list", type=None, installed_only=False,
                uninstalled=False, recommended_only=True,
            ),
            ctx,
        )
        self.assertEqual([runner["id"] for runner in emitted[-1]], ["current"])

    def test_installed_latest_version_stays_recommended(self):
        installed = [Runner(
            id="ppsspp-system", name="PPSSPP", type="ppsspp",
            binary=Path("/usr/bin/ppsspp"), version="v1.20.4",
        )]
        catalog = [Runner(
            id="ppsspp-1-20-3", name="PPSSPP 1.20.3", type="ppsspp",
            binary=MISSING_BINARY, version="1.20.3", status="uninstalled",
        )]
        merged = merge_catalog(installed, catalog)
        self.assertEqual(
            {runner.id for runner in merged if runner.recommended},
            {"ppsspp-system"},
        )

    def test_merge_marks_installed_and_keeps_missing_versions(self):
        installed = [Runner(
            id="caffe-7-10", name="Caffe 7.10", type="caffe",
            binary=Path("/runners/caffe/bin/wine"), version="wine-7.10",
        )]
        catalog = [
            Runner(
                id="caffe-7-10", name="Caffe 7.10", type="caffe",
                binary=MISSING_BINARY, version="7.10", enabled=False,
                status="uninstalled",
            ),
            Runner(
                id="caffe-6-23", name="Caffe 6.23", type="caffe",
                binary=MISSING_BINARY, version="6.23", enabled=False,
                status="uninstalled",
            ),
        ]
        merged = merge_catalog(installed, catalog)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].status, "installed")
        self.assertEqual(merged[1].id, "caffe-6-23")
        self.assertEqual(merged[1].status, "uninstalled")

    def test_merge_matches_verbose_installed_versions(self):
        installed = [
            Runner(
                id="dolphin-system", name="Dolphin", type="dolphin",
                binary=Path("/usr/bin/dolphin-emu"), version="Dolphin 2609",
            ),
            Runner(
                id="ge-proton11-14", name="GE-Proton11-14", type="proton-ge",
                binary=Path("/proton/ge/proton"),
                version="1795427215-GE-Proton11-14",
            ),
        ]
        catalog = [
            Runner(
                id="dolphin-2609", name="Dolphin 2609", type="dolphin",
                binary=MISSING_BINARY, version="2609", enabled=False,
                status="uninstalled",
            ),
            Runner(
                id="dolphin-2606", name="Dolphin 2606", type="dolphin",
                binary=MISSING_BINARY, version="2606", enabled=False,
                status="uninstalled",
            ),
            Runner(
                id="dolphin-2609a", name="Dolphin 2609a", type="dolphin",
                binary=MISSING_BINARY, version="2609a", enabled=False,
                status="uninstalled",
            ),
            Runner(
                id="ge-proton11-14", name="GE-Proton11-14", type="proton-ge",
                binary=MISSING_BINARY, version="11-14", enabled=False,
                status="uninstalled",
            ),
            Runner(
                id="ge-proton11-13", name="GE-Proton11-13", type="proton-ge",
                binary=MISSING_BINARY, version="11-13", enabled=False,
                status="uninstalled",
            ),
        ]
        merged = merge_catalog(installed, catalog)
        missing = {runner.id for runner in merged if not runner.installed}
        self.assertEqual(missing, {"dolphin-2606", "dolphin-2609a", "ge-proton11-13"})

    def test_merge_keeps_distinct_patch_versions(self):
        installed = [Runner(
            id="ppsspp-system", name="PPSSPP", type="ppsspp",
            binary=Path("/usr/bin/ppsspp"), version="v1.20.4",
        )]
        catalog = [
            Runner(id="ppsspp-1-20", name="PPSSPP 1.20", type="ppsspp",
                   binary=MISSING_BINARY, version="1.20", enabled=False, status="uninstalled"),
            Runner(id="ppsspp-1-20-4", name="PPSSPP 1.20.4", type="ppsspp",
                   binary=MISSING_BINARY, version="1.20.4", enabled=False, status="uninstalled"),
        ]
        merged = merge_catalog(installed, catalog)
        missing = {runner.id for runner in merged if not runner.installed}
        self.assertEqual(missing, {"ppsspp-1-20"})

    def test_discovery_cache_disables_uninstalled_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            settings = Settings(paths)
            discovery = Discovery(settings, paths)
            discovery._save_cache(paths.cache_dir / "runners.json", [Runner(
                id="missing-wine", name="Wine 99.0", type="wine",
                binary=MISSING_BINARY, version="99.0", enabled=True,
                status="uninstalled",
            )])
            loaded = discovery.runners()
            found = next(runner for runner in loaded if runner.id == "missing-wine")
            self.assertFalse(found.enabled)
            self.assertEqual(found.status, "uninstalled")

    def test_discovery_ignores_cache_from_before_catalog_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            settings = Settings(paths)
            discovery = Discovery(settings, paths)
            cache_file = paths.cache_dir / "runners.json"
            discovery._save_cache(cache_file, [Runner(
                id="stale-proton", name="Stale Proton", type="proton",
                binary=MISSING_BINARY, status="uninstalled",
            )])
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            cached["cache_version"] = 9
            cache_file.write_text(json.dumps(cached), encoding="utf-8")

            fresh = [Runner(
                id="dw-proton-11-0-17", name="DW Proton 11.0-17", type="proton",
                binary=MISSING_BINARY, status="uninstalled",
            )]
            with patch.object(discovery, "scan", return_value=fresh):
                loaded = discovery.runners()
            self.assertEqual([runner.id for runner in loaded], ["dw-proton-11-0-17"])

    def test_uninstalled_runner_cannot_launch(self):
        runner = Runner(
            id="wine-missing", name="Wine 99.0", type="wine",
            binary=MISSING_BINARY, version="99.0", status="uninstalled",
        )
        game = {"name": "Game", "exe": "/game.exe", "args": "", "env": {}}
        with self.assertRaises(EWTError):
            build_game_command(
                game,
                runner,
                None,
                Settings(Paths(Path("/tmp/ewt-catalog"), Path("/tmp/ewt-catalog-data"))),
                {},
            )


class TestLauncherImports(unittest.TestCase):
    def test_lutris_config_import_hands_off_to_lutris(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config_dir = home / ".local/share/lutris/games"
            config_dir.mkdir(parents=True)
            executable = root / "Game.exe"
            executable.write_bytes(b"exe")
            lutris = root / "lutris"
            lutris.write_text("#!/bin/sh\n", encoding="utf-8")
            (config_dir / "test.yml").write_text(
                "runner: wine\n"
                "game:\n"
                "  name: Imported Game\n"
                f"  exe: {executable}\n"
                "  args: -windowed\n"
                "  working_dir: ''\n",
                encoding="utf-8",
            )
            runners = [
                Runner(id="wine-test", name="Wine", type="wine", binary=Path("/usr/bin/wine")),
                Runner(id="native-linux", name="Native Linux", type="native", binary=Path("/usr/bin/env")),
            ]
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.shutil.which", return_value=str(lutris)
            ):
                counts = import_launchers(store, runners, ["lutris"])
            self.assertEqual(counts["lutris"], 1)
            game = next(iter(store.games().values()))
            self.assertEqual(game["source"], "lutris")
            self.assertEqual(game["runner_id"], "wine-test")
            self.assertEqual(game["exe"], str(executable))
            self.assertEqual(game["launch_command"], [str(lutris), "lutris:rungame/test"])
            argv, _, _ = build_game_command(game, runners[0], None, Settings(Paths(root / "c", root / "d")), {})
            self.assertEqual(argv, [str(lutris), "lutris:rungame/test"])

    def test_lutris_handoff_prefers_lutris_wine_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config_dir = home / ".local/share/lutris/games"
            config_dir.mkdir(parents=True)
            executable = root / "Game.exe"
            executable.write_bytes(b"exe")
            lutris = root / "lutris"
            lutris.write_text("#!/bin/sh\n", encoding="utf-8")
            (config_dir / "test.yml").write_text(
                "runner: wine\n"
                "game:\n"
                "  name: Imported Game\n"
                f"  exe: {executable}\n",
                encoding="utf-8",
            )
            runners = [
                Runner(id="wine-system", name="Wine", type="wine", binary=Path("/usr/bin/wine")),
                Runner(id="lutris-wine-7-2-2", name="Lutris Wine", type="lutris-wine", binary=Path("/tmp/wine")),
                Runner(id="native-linux", name="Native Linux", type="native", binary=Path("/usr/bin/env")),
            ]
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.shutil.which", return_value=str(lutris)
            ):
                counts = import_launchers(store, runners, ["lutris"])
            self.assertEqual(counts["lutris"], 1)
            game = next(iter(store.games().values()))
            self.assertEqual(game["runner_id"], "lutris-wine-7-2-2")
            self.assertEqual(game["launch_command"], [str(lutris), "lutris:rungame/test"])

    def test_lutris_import_falls_back_when_lutris_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            config_dir = home / ".local/share/lutris/games"
            config_dir.mkdir(parents=True)
            executable = root / "Game.exe"
            executable.write_bytes(b"exe")
            (config_dir / "test.yml").write_text(
                "runner: wine\n"
                "game:\n"
                "  name: Imported Game\n"
                f"  exe: {executable}\n",
                encoding="utf-8",
            )
            runner = Runner(id="wine-test", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.shutil.which", return_value=None
            ):
                counts = import_launchers(store, [runner], ["lutris"])
            self.assertEqual(counts["lutris"], 1)
            game = next(iter(store.games().values()))
            self.assertEqual(game["runner_id"], "wine-test")
            self.assertIsNone(game["launch_command"])

    def test_lutris_database_game_import_uses_matched_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            configs_dir = home / ".local/share/lutris/games"
            configs_dir.mkdir(parents=True)
            game_dir = home / "Games/ea-app"
            exe = (
                game_dir / "drive_c/Program Files/Electronic Arts/EA Desktop/"
                "EA Desktop/EALauncher.exe"
            )
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"exe")

            connection = sqlite3.connect(home / ".local/share/lutris/pga.db")
            try:
                connection.execute(
                    "CREATE TABLE games (id INTEGER, name TEXT, slug TEXT, runner TEXT, "
                    "directory TEXT, executable TEXT, configpath TEXT, service_id TEXT, "
                    "installed INTEGER)"
                )
                connection.executemany(
                    "INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (1, "EA App", "ea-app", "wine", str(game_dir), "", "", None, 1),
                        (2, "Need for Speed Unbound", "ea-app", "wine", str(game_dir), "", "", None, 1),
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            config_body = (
                "game:\n"
                "  name: EA App\n"
                "  exe: drive_c/Program Files/Electronic Arts/EA Desktop/"
                "EA Desktop/EALauncher.exe\n"
                "  prefix: " + str(game_dir) + "\n"
                "  args: origin2://game/launch?offerIds=196787\n"
                "game_slug: ea-app\n"
                "slug: ea-app-standard\n"
            )
            (configs_dir / "ea-app-standard-1.yml").write_text(config_body, encoding="utf-8")
            (configs_dir / "need-for-speed-unbound-ea_app-2.yml").write_text(
                config_body, encoding="utf-8"
            )

            lutris = root / "lutris"
            lutris.write_text("#!/bin/sh\n", encoding="utf-8")
            runners = [
                Runner(id="wine-system", name="Wine", type="wine", binary=Path("/usr/bin/wine")),
                Runner(id="native-linux", name="Native Linux", type="native", binary=Path("/usr/bin/env")),
            ]
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.shutil.which", return_value=str(lutris)
            ):
                counts = import_launchers(store, runners, ["lutris"])

            self.assertEqual(counts["lutris"], 1)
            game = next(iter(store.games().values()))
            self.assertEqual(game["name"], "Need for Speed Unbound")
            self.assertEqual(game["exe"], str(exe))
            self.assertEqual(game["args"], "origin2://game/launch?offerIds=196787")
            self.assertEqual(game["runner_id"], "wine-system")
            self.assertEqual(game["launch_command"], [str(lutris), "lutris:rungameid/2"])
            argv, _, _ = build_game_command(
                game, runners[0], None, Settings(Paths(root / "c", root / "d")), {}
            )
            self.assertEqual(argv, [str(lutris), "lutris:rungameid/2"])

    def test_lutris_games_sharing_one_launcher_are_all_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            configs_dir = home / ".local/share/lutris/games"
            configs_dir.mkdir(parents=True)
            game_dir = home / "Games/ea-app"
            exe = game_dir / "drive_c/EA Desktop/EALauncher.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"exe")

            connection = sqlite3.connect(home / ".local/share/lutris/pga.db")
            try:
                connection.execute(
                    "CREATE TABLE games (id INTEGER, name TEXT, slug TEXT, runner TEXT, "
                    "directory TEXT, executable TEXT, configpath TEXT, service_id TEXT, "
                    "installed INTEGER)"
                )
                connection.executemany(
                    "INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (2, "Need for Speed Unbound", "ea-app", "wine", str(game_dir), "", "unbound-2", None, 1),
                        (3, "Need for Speed Hot Pursuit", "hot-pursuit", "wine", str(game_dir), "", "hot-pursuit-3", None, 1),
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            for stem, name in (
                ("unbound-2", "Need for Speed Unbound"),
                ("hot-pursuit-3", "Need for Speed Hot Pursuit"),
            ):
                (configs_dir / f"{stem}.yml").write_text(
                    f'name: "{name}"\ngame_slug: {stem}\n'
                    "game:\n"
                    "  exe: drive_c/EA Desktop/EALauncher.exe\n"
                    f"  prefix: {game_dir}\n",
                    encoding="utf-8",
                )
            lutris = root / "lutris"
            lutris.write_text("#!/bin/sh\n", encoding="utf-8")
            runners = [
                Runner(id="wine-system", name="Wine", type="wine", binary=Path("/usr/bin/wine")),
            ]
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.shutil.which", return_value=str(lutris)
            ):
                counts = import_launchers(store, runners, ["lutris"])

            self.assertEqual(counts["lutris"], 2)
            self.assertEqual(
                sorted(game["name"] for game in store.games().values()),
                ["Need for Speed Hot Pursuit", "Need for Speed Unbound"],
            )
            self.assertEqual(
                sorted(game["source_ref"] for game in store.games().values()),
                ["lutris:rungameid/2", "lutris:rungameid/3"],
            )

    def test_lutris_service_game_without_exe_is_imported_by_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            configs_dir = home / ".local/share/lutris/games"
            configs_dir.mkdir(parents=True)
            connection = sqlite3.connect(home / ".local/share/lutris/pga.db")
            try:
                connection.execute(
                    "CREATE TABLE games (id INTEGER, name TEXT, slug TEXT, runner TEXT, "
                    "directory TEXT, executable TEXT, configpath TEXT, service_id TEXT, "
                    "installed INTEGER)"
                )
                connection.execute(
                    "INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        4, "Need for Speed Most Wanted", "need-for-speed-most-wanted",
                        "wine", "", None, "need-for-speed-most-wanted-1795982290",
                        "71530", 1,
                    ),
                )
                connection.commit()
            finally:
                connection.close()
            (configs_dir / "need-for-speed-most-wanted-1795982290.yml").write_text(
                'name: "Need for Speed™ Most Wanted"\n'
                "game_slug: need-for-speed-most-wanted\n"
                "service: ea_app\n"
                "service_id: '71530'\n"
                "wine:\n"
                "  version: GE-Proton11-14-x86_64\n",
                encoding="utf-8",
            )
            lutris = root / "lutris"
            lutris.write_text("#!/bin/sh\n", encoding="utf-8")
            runners = [
                Runner(id="wine-system", name="Wine", type="wine", binary=Path("/usr/bin/wine")),
            ]
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.shutil.which", return_value=str(lutris)
            ):
                counts = import_launchers(store, runners, ["lutris"])

            self.assertEqual(counts["lutris"], 1)
            game = next(iter(store.games().values()))
            self.assertEqual(game["name"], "Need for Speed Most Wanted")
            self.assertIsNone(game.get("exe"))
            self.assertEqual(game["source_ref"], "lutris:rungameid/4")
            self.assertEqual(game["launch_command"], [str(lutris), "lutris:rungameid/4"])
            argv, _, _ = build_game_command(
                game, runners[0], None, Settings(Paths(root / "c", root / "d")), {}
            )
            self.assertEqual(argv, [str(lutris), "lutris:rungameid/4"])

    def test_bottles_import_does_not_create_unused_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            bottle_dir = home / ".local/share/bottles/bottles/Empty"
            bottle_dir.mkdir(parents=True)
            (bottle_dir / "bottle.yml").write_text(
                "Name: Empty\nPath: Empty\nRunner: wine-system\nPrograms: {}\n",
                encoding="utf-8",
            )
            runner = Runner(id="wine-system", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
            store = Store(Paths(root / "config", root / "data"))
            with patch.dict(os.environ, {"HOME": str(home)}), patch(
                "elowinetool.launchers.run_command",
                return_value=SimpleNamespace(stdout="[]"),
            ):
                counts = import_launchers(store, [runner], ["bottles"])
            self.assertEqual(counts["bottles"], 0)
            self.assertEqual(store.prefixes(), {})

    def test_rom_import_routes_new_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rom_root = root / "ROMs"
            flash = rom_root / "Flash"
            j2me = rom_root / "J2ME"
            html = rom_root / "HTML"
            ps2 = rom_root / "PS2"
            ps1 = rom_root / "PS1"
            dos = rom_root / "DOS" / "DOS Game"
            for directory in (flash, j2me, html, ps2, ps1, dos):
                directory.mkdir(parents=True)

            (flash / "cellcraft.swf").write_bytes(b"swf")
            (j2me / "GoGamz-god-of-war-betrayal.jar").write_bytes(b"jar")
            (html / "Ball Bros Game.htm").write_text("<html></html>", encoding="utf-8")
            for folder, name in ((ps2, "MGS"), (ps1, "LSD")):
                (folder / f"{name}.cue").write_text("FILE", encoding="utf-8")
                (folder / f"{name}.bin").write_bytes(b"bin")
            (ps2 / "Unpaired.bin").write_bytes(b"bin")
            (rom_root / "README.md").write_text("docs", encoding="utf-8")
            (dos / "RUNME.BAT").write_text("@echo off\n", encoding="utf-8")
            (dos / "SETUP.EXE").write_bytes(b"exe")

            retro = Runner(
                id="retroarch-test", name="RetroArch", type="retroarch",
                binary=Path("/usr/bin/retroarch"),
                cores=[
                    {"id": "mednafen_psx", "name": "Beetle PSX", "system": "PlayStation", "path": "/core/psx.so"},
                    {"id": "pcsx2", "name": "LRPS2", "system": "PlayStation 2", "path": "/core/pcsx2.so"},
                    {"id": "freej2me_plus", "name": "FreeJ2ME+", "system": "Java ME", "path": "/core/j2me.so"},
                ],
            )
            runners = [
                retro,
                Runner(id="ruffle-test", name="Ruffle", type="ruffle", binary=Path("/usr/bin/ruffle")),
                Runner(id="browser-test", name="Chromium", type="browser", binary=Path("/usr/bin/chromium")),
                Runner(id="dosbox-test", name="DOSBox", type="dosbox", binary=Path("/usr/bin/dosbox")),
            ]
            store = Store(Paths(root / "config", root / "data"))
            settings = Settings(Paths(root / "config", root / "data"))

            count = import_roms(store, settings, runners, [rom_root])
            self.assertEqual(count, 6)
            games = {game["id"]: game for game in store.games().values()}
            self.assertEqual(games["cellcraft"]["runner_id"], "ruffle-test")
            self.assertEqual(
                games["gogamz-god-of-war-betrayal"]["core_id"], "freej2me_plus",
            )
            self.assertEqual(games["ball-bros-game"]["runner_id"], "browser-test")
            self.assertEqual(games["mgs"]["core_id"], "pcsx2")
            self.assertEqual(games["lsd"]["core_id"], "mednafen_psx")
            self.assertEqual(games["dos-game"]["exe"], str(dos / "RUNME.BAT"))
            self.assertFalse(any(str(game.get("rom", "")).endswith(".bin") for game in games.values()))


class TestSteamImport(unittest.TestCase):
    def _steam_library(self, root: Path, exes: list[str]) -> tuple[Path, Store, Settings]:
        steam = root / "steam"
        common = steam / "steamapps/common/Yume Nikki"
        for relative in exes:
            target = common / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"exe")
        (steam / "steamapps/appmanifest_650700.acf").write_text(
            '"AppState"\n{\n\t"appid"\t\t"650700"\n'
            '\t"name"\t\t"Yume Nikki"\n\t"installdir"\t\t"Yume Nikki"\n}\n',
            encoding="utf-8",
        )
        paths = Paths(root / "config", root / "data")
        return steam, Store(paths), Settings(paths)

    def _runners(self) -> list[Runner]:
        return [
            Runner(id="steam-client", name="Steam", type="steam", binary=Path("/usr/bin/steam")),
            Runner(
                id="proton-experimental", name="Proton Experimental", type="proton",
                binary=Path("/proton"),
            ),
        ]

    def test_nested_windows_executable_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam, store, settings = self._steam_library(Path(tmp), ["yumenikki/RPG_RT.exe"])
            with patch("elowinetool.games.steam_libraries", return_value=[steam]):
                created, updated = import_steam(store, settings, self._runners())
            self.assertEqual((created, updated), (1, 0))
            game = next(iter(store.games().values()))
            self.assertEqual(game["runner_id"], "proton-experimental")
            self.assertEqual(game["exe"], str(steam / "steamapps/common/Yume Nikki/yumenikki/RPG_RT.exe"))
            self.assertTrue(game["launch_via_steam"])
            self.assertIn("Windows executable", game["notes"])

    def test_steam_compat_prefix_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam, store, settings = self._steam_library(Path(tmp), ["yumenikki/RPG_RT.exe"])
            compat = steam / "steamapps/compatdata/650700"
            (compat / "pfx").mkdir(parents=True)
            with patch("elowinetool.games.steam_libraries", return_value=[steam]):
                import_steam(store, settings, self._runners())
            game = next(iter(store.games().values()))
            self.assertEqual(game["prefix_id"], "yume-nikki-steam-prefix")
            prefix = store.get_prefix("yume-nikki-steam-prefix")
            self.assertEqual(prefix["path"], str(compat))
            self.assertEqual(prefix["runner_id"], "proton-experimental")

    def test_steam_import_corrects_misclassified_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam, store, settings = self._steam_library(root, ["yumenikki/RPG_RT.exe"])
            store.add_game(make_game(
                "Yume Nikki", runner_id="steam-client", source="steam",
                steam_appid="650700", workdir=str(steam / "steamapps/common/Yume Nikki"),
            ))
            with patch("elowinetool.games.steam_libraries", return_value=[steam]):
                created, updated = import_steam(store, settings, self._runners())
            self.assertEqual((created, updated), (0, 1))
            game = next(iter(store.games().values()))
            self.assertEqual(game["runner_id"], "proton-experimental")
            self.assertTrue(game["exe"].endswith("RPG_RT.exe"))
            self.assertTrue(game["launch_via_steam"])
            self.assertIsNone(game.get("prefix_id"))

    def test_ambiguous_nested_executables_stay_on_steam(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam, store, settings = self._steam_library(
                Path(tmp), ["LaunchPad/LaunchPad.exe", "LaunchPad/7za.exe"]
            )
            with patch("elowinetool.games.steam_libraries", return_value=[steam]):
                created, _ = import_steam(store, settings, self._runners())
            self.assertEqual(created, 1)
            game = next(iter(store.games().values()))
            self.assertEqual(game["runner_id"], "steam-client")
            self.assertIsNone(game.get("exe"))


class TestSteamDependencies(unittest.TestCase):
    @staticmethod
    def _write_manifest(steam: Path, appid: str, name: str, installdir: str) -> None:
        steamapps = steam / "steamapps"
        steamapps.mkdir(parents=True, exist_ok=True)
        (steamapps / f"appmanifest_{appid}.acf").write_text(
            '"AppState"\n{\n'
            f'\t"appid"\t\t"{appid}"\n'
            f'\t"name"\t\t"{name}"\n'
            f'\t"installdir"\t\t"{installdir}"\n'
            "}\n",
            encoding="utf-8",
        )

    def test_steam_import_keeps_redistributables_out_of_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam = Path(tmp) / "steam"
            common = steam / "steamapps/common/Game"
            common.mkdir(parents=True)
            (common / "Game.exe").write_bytes(b"exe")
            self._write_manifest(steam, "650700", "Game", "Game")
            self._write_manifest(
                steam, "228980", "Steamworks Common Redistributables",
                "Steamworks Common Redistributables",
            )
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            store = Store(paths)
            runners = [
                Runner(id="steam-client", name="Steam", type="steam", binary=Path("/usr/bin/steam")),
                Runner(id="proton-test", name="Proton", type="proton", binary=Path("/proton")),
            ]
            with patch("elowinetool.games.steam_libraries", return_value=[steam]):
                created, updated = import_steam(store, Settings(paths), runners)
            self.assertEqual((created, updated), (1, 0))
            self.assertEqual(
                [game["steam_appid"] for game in store.games().values()],
                ["650700"],
            )

    def test_discover_returns_read_only_dependency_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            steam = Path(tmp) / "steam"
            installdir = "Steamworks Common Redistributables"
            (steam / "steamapps/common" / installdir).mkdir(parents=True)
            self._write_manifest(steam, "228980", installdir, installdir)
            self._write_manifest(steam, "650700", "Game", "Game")
            with patch("elowinetool.steam_dependencies.steam_libraries", return_value=[steam]):
                entries = discover_steam_dependencies()
            self.assertEqual(len(entries), 1)
            entry = entries[0]
            self.assertEqual(entry.appid, "228980")
            self.assertEqual(entry.kind, "Redistributable")
            self.assertEqual(entry.status, "Installed")
            self.assertEqual(
                entry.to_dict()["path"], str(steam / "steamapps/common" / installdir),
            )

    def test_existing_dependency_record_is_hidden_from_cli_game_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            store = Store(paths)
            store.add_game(make_game(
                "Game", runner_id="proton-test", steam_appid="650700",
            ))
            store.add_game(make_game(
                "Steamworks Common Redistributables", runner_id="steam-client",
                steam_appid="228980",
            ))
            emitted: list[Any] = []
            ctx = SimpleNamespace(store=store, emit=lambda data, _text: emitted.append(data))
            cmd_games(SimpleNamespace(action="list", installed_only=False), ctx)
            self.assertEqual([game["name"] for game in emitted[-1]], ["Game"])

    def test_cli_lists_dependencies_without_writing(self):
        entry = SteamDependency(
            appid="228980", name="Steamworks Common Redistributables",
            kind="Redistributable", path=Path("/steamapps/common/Steamworks Common Redistributables"),
        )
        emitted: list[Any] = []
        ctx = SimpleNamespace(emit=lambda data, _text: emitted.append(data))
        with patch("elowinetool.cli.discover_steam_dependencies", return_value=[entry]):
            cmd_steam_dependencies(SimpleNamespace(), ctx)
        self.assertEqual(emitted[0][0]["appid"], "228980")
        self.assertEqual(emitted[0][0]["kind"], "Redistributable")


class TestSteamOwnedMetadata(unittest.TestCase):
    class _Response:
        def __init__(self, payload: bytes):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit=None):
            return self.payload

    class _Opener:
        def __init__(self, payload: bytes):
            self.response = TestSteamOwnedMetadata._Response(payload)
            self.request = None
            self.timeout = None

        def open(self, request, timeout=None):
            self.request = request
            self.timeout = timeout
            return self.response

    def test_fetch_sends_key_as_header_and_never_executes_anything(self):
        payload = json.dumps({
            "response": {"games": [
                {"appid": 100, "name": "Installed Game", "playtime_forever": 60},
                {"appid": 200, "name": "Owned Game", "playtime_forever": 0},
                {"appid": 300, "name": "Steam Linux Runtime", "playtime_forever": 0},
            ]},
        }).encode()
        opener = self._Opener(payload)
        with patch("subprocess.Popen") as popen:
            owned = fetch_owned_games(
                "secret-key", "76561198000000000", timeout=3, opener=opener,
            )
        self.assertEqual(
            [(item.appid, item.name) for item in owned],
            [("100", "Installed Game"), ("200", "Owned Game")],
        )
        self.assertNotIn("secret-key", opener.request.full_url)
        self.assertEqual(opener.request.get_header("X-webapi-key"), "secret-key")
        self.assertEqual(opener.timeout, 3)
        self.assertIn("include_played_free_games=1", opener.request.full_url)
        popen.assert_not_called()

    def test_fetch_rejects_oversized_response(self):
        opener = self._Opener(b"x" * (4 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(EWTError, "too large"):
            fetch_owned_games("secret-key", "76561198000000000", opener=opener)

    def test_detect_steam_id_prefers_most_recent_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "steam"
            (root / "config").mkdir(parents=True)
            (root / "loginusers.vdf").write_text(
                '"loginusers.vdf"\n{\n'
                '  "users"\n  {\n'
                '    "76561198000000001" { "AccountName" "old" "Timestamp" "100" }\n'
                '    "76561198000000002" { "AccountName" "new" "Timestamp" "900" }\n'
                '  }\n}\n',
                encoding="utf-8",
            )
            with patch("elowinetool.steam_owned.find_steam_roots", return_value=[root]):
                self.assertEqual(detect_steam_id(), "76561198000000002")

    def test_plan_previews_installed_and_uninstalled_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Paths(Path(tmp) / "config", Path(tmp) / "data"))
            runner = Runner(
                id="steam-client", name="Steam client", type="steam",
                binary=Path("/usr/bin/steam"),
            )
            owned = [
                OwnedGame("100", "Installed Game"),
                OwnedGame("200", "Owned Game"),
            ]
            plan = build_owned_plan(store, owned, [runner], {"100"})
            self.assertEqual([entry.action for entry in plan], ["create", "create"])
            self.assertEqual([entry.installed for entry in plan], [True, False])
            self.assertIs(plan[0].game["installed"], True)
            self.assertIs(plan[1].game["installed"], False)
            self.assertEqual(plan[1].game["runner_id"], "steam-client")
            self.assertEqual(plan[1].game["source"], "steam-owned")
            preview = format_owned_plan(plan, len(owned))
            self.assertIn("not installed locally", preview)
            self.assertIn("Preview only", preview)
            created, updated = apply_owned_plan(store, plan)
            self.assertEqual((created, updated), (2, 0))
            self.assertEqual(len(store.games()), 2)

    def test_missing_local_manifests_do_not_mark_existing_games_uninstalled(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Paths(Path(tmp) / "config", Path(tmp) / "data"))
            store.add_game(make_game(
                "Existing Steam Game", source="steam", steam_appid="100",
            ))
            with patch("elowinetool.steam_owned.local_installed_appids", return_value=set()):
                plan = build_owned_plan(store, [OwnedGame("100", "Existing Steam Game")])
            self.assertEqual(plan, [])

    def test_cli_requires_confirmation_before_saving_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Paths(Path(tmp) / "config", Path(tmp) / "data"))
            emitted: list[Any] = []
            ctx = SimpleNamespace(
                store=store, runners=[],
                emit=lambda data, message: emitted.append((data, message)),
            )
            args = SimpleNamespace(
                action="import-steam-owned", steam_id="76561198000000000",
                api_key="secret-key", timeout=1, yes=False,
            )
            owned = [OwnedGame("200", "Owned Game")]
            with patch("elowinetool.cli.fetch_owned_games", return_value=owned), \
                    patch("elowinetool.steam_owned.local_installed_appids", return_value=set()):
                cmd_games(args, ctx)
            self.assertEqual(store.games(), {})
            self.assertNotIn("secret-key", json.dumps(emitted))
            args.yes = True
            with patch("elowinetool.cli.fetch_owned_games", return_value=owned), \
                    patch("elowinetool.steam_owned.local_installed_appids", return_value=set()):
                cmd_games(args, ctx)
            self.assertEqual(len(store.games()), 1)

    def test_not_installed_games_cannot_be_launched(self):
        runner = Runner(
            id="steam-client", name="Steam client", type="steam",
            binary=Path("/usr/bin/steam"),
        )
        settings = Settings(Paths(Path("/tmp/ewt-owned"), Path("/tmp/ewt-owned-data")))
        game = make_game(
            "Owned Game", runner_id="steam-client", source="steam-owned",
            steam_appid="200", launch_via_steam=True, installed=False,
        )
        with self.assertRaisesRegex(EWTError, "not installed"):
            build_game_command(game, runner, None, settings, {})
        self.assertTrue(is_game_installed(make_game("Legacy", exe="/game.exe")))
        self.assertFalse(is_game_installed({"name": "Legacy", "installed": "false"}))


class TestNativeDetection(unittest.TestCase):
    def test_find_game_binary_ignores_libraries_and_uploaders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Super Hexagon"
            (root / "lib64").mkdir(parents=True)
            game_binary = root / "SuperHexagon"
            game_binary.write_bytes(b"\x7fELF")
            game_binary.chmod(0o755)
            library = root / "lib64" / "libsteam_api.so"
            library.write_bytes(b"\x7fELF")
            library.chmod(0o755)
            uploader = root / "OHWorkshopUploaderLinux"
            uploader.write_bytes(b"\x7fELF")
            uploader.chmod(0o755)
            found = find_native_executable(root, "Super Hexagon", "221640")
            self.assertEqual(found, game_binary)

    def test_shell_launcher_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Factorio"
            root.mkdir()
            launcher = root / "factorio"
            launcher.write_text("#!/bin/bash\nexec ./bin/factorio\n", encoding="utf-8")
            launcher.chmod(0o755)
            self.assertEqual(find_native_executable(root, "Factorio", "427520"), launcher)


class TestLauncherDetection(unittest.TestCase):
    def test_detect_launchers_excludes_lutris_games(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            bin_dir = home / "bin"
            bin_dir.mkdir(parents=True)
            lutris = bin_dir / "lutris"
            steam = bin_dir / "steam"
            bedrock = bin_dir / "BedrockOnLinux-2.3.1-x86_64.AppImage"
            for path in (lutris, steam, bedrock):
                path.write_text("#!/bin/sh\n", encoding="utf-8")

            data_root = home / ".local/share/lutris"
            configs_dir = data_root / "games"
            configs_dir.mkdir(parents=True)
            game_dir = home / "Games/ea-app"
            exe = (
                game_dir / "drive_c/Program Files/Electronic Arts/EA Desktop/"
                "EA Desktop/EALauncher.exe"
            )
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"exe")

            connection = sqlite3.connect(data_root / "pga.db")
            try:
                connection.execute(
                    "CREATE TABLE games (id INTEGER, name TEXT, slug TEXT, runner TEXT, "
                    "directory TEXT, executable TEXT, configpath TEXT, service_id TEXT, "
                    "installed INTEGER)"
                )
                connection.executemany(
                    "INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (1, "EA App", "ea-app", "wine", str(game_dir), "", "", None, 1),
                        (2, "Need for Speed Unbound", "ea-app", "wine", str(game_dir), "", "", None, 1),
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            def config_text(args: str = "") -> str:
                text = (
                    "game:\n"
                    "  name: EA App\n"
                    "  exe: drive_c/Program Files/Electronic Arts/EA Desktop/"
                    "EA Desktop/EALauncher.exe\n"
                    "  prefix: " + str(game_dir) + "\n"
                )
                if args:
                    text += "  args: " + args + "\n"
                return text + "game_slug: ea-app\nslug: ea-app-standard\n"

            (configs_dir / "ea-app-standard-1.yml").write_text(config_text(), encoding="utf-8")
            (configs_dir / "need-for-speed-unbound-ea_app-2.yml").write_text(
                config_text("origin2://game/launch?offerIds=196787"), encoding="utf-8"
            )

            shortcuts = game_dir / "drive_c/proton_shortcuts"
            shortcuts.mkdir(parents=True)
            (shortcuts / "EA.desktop").write_text(
                "[Desktop Entry]\n"
                f"Path={game_dir}/drive_c/Program Files/Electronic Arts/EA Desktop/"
                "13.836.0.6349/EA Desktop\n",
                encoding="utf-8",
            )

            tools = {
                "lutris": str(lutris),
                "steam": str(steam),
                "bedrock-on-linux": str(bedrock),
            }
            with patch("elowinetool.launchers.Path.home", return_value=home), patch(
                "elowinetool.launchers.shutil.which", side_effect=lambda name: None
            ):
                entries = detect_launchers(tools)

            by_id = {entry.id: entry for entry in entries}
            self.assertIn("steam", by_id)
            self.assertIn("lutris", by_id)
            self.assertIn("bedrock-on-linux", by_id)
            self.assertEqual(by_id["bedrock-on-linux"].version, "2.3.1")
            ea = by_id["lutris-ea-app"]
            self.assertEqual(ea.kind, "Game client")
            self.assertEqual(ea.command, [str(lutris), "lutris:rungameid/1"])
            self.assertEqual(ea.version, "13.836.0.6349")

            self.assertFalse(any(
                entry.id.startswith("lutris-game-") for entry in entries
            ))
            self.assertFalse(any(
                "Need for Speed" in entry.name for entry in entries
            ))

    def test_native_storefronts_are_metadata_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = {}
            for candidate in {
                candidate
                for _id, _name, _kind, candidates in METADATA_LAUNCHERS
                for candidate in candidates
            }:
                path = root / candidate
                path.write_text("#!/bin/sh\n", encoding="utf-8")
            for launcher_id, _name, _kind, candidates in METADATA_LAUNCHERS:
                tools[candidates[0]] = str(root / candidates[0])

            with patch("elowinetool.launchers.Path.home", return_value=root), patch(
                "elowinetool.launchers.shutil.which", side_effect=lambda name: None
            ):
                entries = detect_launchers(tools)

            by_id = {entry.id: entry for entry in entries}
            self.assertEqual(len(by_id), len(METADATA_LAUNCHERS))
            for launcher_id, _name, kind, _candidates in METADATA_LAUNCHERS:
                entry = by_id[f"storefront-{launcher_id}"]
                self.assertTrue(entry.metadata_only)
                self.assertEqual(entry.kind, kind)
                self.assertEqual(entry.source, "metadata")
                self.assertEqual(entry.command, [])
                self.assertIn("Metadata only", entry.command_text)
                self.assertNotIn(launcher_id, LAUNCHERS)
            with self.assertRaisesRegex(EWTError, "metadata-only"):
                launch_launcher(by_id["storefront-gog-galaxy"])

    def test_lutris_client_suppresses_native_metadata_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lutris = root / "lutris"
            ea_app = root / "ea-app"
            for path in (lutris, ea_app):
                path.write_text("#!/bin/sh\n", encoding="utf-8")
            tools = {"lutris": str(lutris), "ea-app": str(ea_app)}
            record = {
                "id": 1, "name": "EA App", "slug": "ea-app", "runner": "wine",
                "prefix": None, "config_file": str(root / "ea.yml"),
            }
            with patch(
                "elowinetool.launchers._lutris_records", return_value=[record]
            ), patch(
                "elowinetool.launchers.shutil.which", side_effect=lambda name: None
            ):
                entries = detect_launchers(tools)

            by_id = {entry.id: entry for entry in entries}
            self.assertIn("lutris-ea-app", by_id)
            self.assertNotIn("storefront-ea-app", by_id)


class TestMinecraftDetection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.paths = Paths(self.root / "config", self.root / "data")
        self.settings = Settings(self.paths)
        self.native = Runner(
            id="native-linux", name="Native Linux", type="native",
            binary=Path("/usr/bin/env"),
        )
        self.runners = [self.native]

    def tearDown(self):
        self.tmp.cleanup()

    def _detect(self, launchers: dict[str, str]):
        def fake_which(name: str) -> str | None:
            path = self.bin / name
            return str(path) if name in launchers else None

        with patch("elowinetool.minecraft.Path.home", return_value=self.home), patch(
            "elowinetool.minecraft.shutil.which", side_effect=fake_which
        ):
            return detect_minecraft(self.settings, self.runners)

    def _import(self, launchers: dict[str, str]):
        def fake_which(name: str) -> str | None:
            path = self.bin / name
            return str(path) if name in launchers else None

        store = Store(self.paths)
        with patch("elowinetool.minecraft.Path.home", return_value=self.home), patch(
            "elowinetool.minecraft.shutil.which", side_effect=fake_which
        ):
            return store, import_minecraft(store, self.settings, self.runners)

    def test_official_java_version(self):
        version_dir = self.home / ".minecraft/versions/1.21.10"
        version_dir.mkdir(parents=True)
        (version_dir / "1.21.10.json").write_text(
            '{"id": "1.21.10", "type": "release"}', encoding="utf-8"
        )
        entries = self._detect({"minecraft-launcher": "minecraft-launcher"})
        java = [entry for entry in entries if entry.edition == "Java"]
        self.assertEqual(len(java), 1)
        self.assertEqual(java[0].version, "1.21.10")
        self.assertEqual(java[0].source, "official-launcher")
        self.assertEqual(java[0].exe, self.bin / "minecraft-launcher")
        self.assertEqual(java[0].runner_id, "native-linux")
        self.assertFalse(any(entry.edition == "Bedrock" for entry in entries))

    def test_official_java_prefers_distribution_wrapper(self):
        version_dir = self.home / ".minecraft/versions/1.21.10"
        version_dir.mkdir(parents=True)
        (version_dir / "1.21.10.json").write_text(
            '{"id": "1.21.10", "type": "release"}', encoding="utf-8"
        )
        entries = self._detect({
            "minecraft-launcher.sh": "minecraft-launcher.sh",
            "minecraft-launcher": "minecraft-launcher",
        })
        java = next(entry for entry in entries if entry.edition == "Java")
        self.assertEqual(java.exe, self.bin / "minecraft-launcher.sh")

    def test_prism_instance_uses_launch_argument(self):
        instance = self.home / ".local/share/PrismLauncher/instances/FabulouslyOptimized"
        instance.mkdir(parents=True)
        (instance / "mmc-pack.json").write_text(
            '{"components": [{"uid": "net.minecraft", "version": "1.20.4"}]}',
            encoding="utf-8",
        )
        (instance / "instance.cfg").write_text("name=Fabulously Optimized\n", encoding="utf-8")
        entries = self._detect({"prismlauncher": "prismlauncher"})
        prism = next(entry for entry in entries if entry.source == "prism-instance")
        self.assertEqual(prism.version, "1.20.4")
        self.assertIn("FabulouslyOptimized", prism.args)
        self.assertIn("--launch", prism.args)

    def test_bedrock_on_linux_selected_version_imports(self):
        root = self.home / ".local/share/bedrock-on-linux"
        game_dir = root / "games/release/1.26.65.1"
        game_dir.mkdir(parents=True)
        (root / "settings.json").write_text(
            '{"mc_version": "1.26.65.1", "game_dir": "' + str(game_dir) + '"}',
            encoding="utf-8",
        )
        (game_dir / ".bedrock-on-linux-install.json").write_text(
            '{"version": "1.26.65.1", "edition": "release"}', encoding="utf-8"
        )
        launcher = self.bin / "bedrock-on-linux"
        launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        launcher.chmod(0o755)
        entries = self._detect({"bedrock-on-linux": "bedrock-on-linux"})
        bol = [entry for entry in entries if entry.source == "bedrock-on-linux"]
        self.assertEqual(len(bol), 1)
        self.assertEqual(bol[0].version, "1.26.65.1")
        self.assertEqual(bol[0].args, "play")
        self.assertEqual(bol[0].runner_id, "native-linux")

        store, (created, updated) = self._import({"bedrock-on-linux": "bedrock-on-linux"})
        self.assertEqual((created, updated), (1, 0))
        game = next(iter(store.games().values()))
        argv, _, cwd = build_game_command(game, self.native, None, self.settings, {})
        self.assertEqual(argv, [str(launcher), "play"])
        self.assertEqual(cwd, str(root))

    def test_bedrock_on_linux_non_selected_version_is_detected_not_imported(self):
        root = self.home / ".local/share/bedrock-on-linux"
        current = root / "games/release/1.26.65.1"
        older = root / "games/release/1.26.60.0"
        for version_dir in (current, older):
            version_dir.mkdir(parents=True)
            (version_dir / ".bedrock-on-linux-install.json").write_text(
                f'{{"version": "{version_dir.name}"}}', encoding="utf-8"
            )
        (root / "settings.json").write_text(
            f'{{"mc_version": "1.26.65.1", "game_dir": "{current}"}}', encoding="utf-8"
        )
        entries = self._detect({"bedrock-on-linux": "bedrock-on-linux"})
        bol = [entry for entry in entries if entry.source == "bedrock-on-linux"]
        self.assertEqual(len(bol), 2)
        by_version = {entry.version: entry for entry in bol}
        self.assertEqual(by_version["1.26.65.1"].runner_id, "native-linux")
        self.assertIsNone(by_version["1.26.60.0"].runner_id)

        store, (created, _) = self._import({"bedrock-on-linux": "bedrock-on-linux"})
        self.assertEqual(created, 1)
        self.assertEqual(len(store.games()), 1)

    def test_bedrock_apk_with_mcpelauncher(self):
        downloads = self.home / "Downloads"
        downloads.mkdir()
        apk = downloads / "minecraft-1.21.80.apk"
        apk.write_bytes(b"apk")
        entries = self._detect({"mcpelauncher-ui-qt": "mcpelauncher-ui-qt"})
        bedrock = [entry for entry in entries if entry.edition == "Bedrock"]
        self.assertEqual(len(bedrock), 1)
        self.assertEqual(bedrock[0].version, "1.21.80")
        self.assertEqual(bedrock[0].source, "mcpelauncher")
        self.assertEqual(bedrock[0].exe, self.bin / "mcpelauncher-ui-qt")

    def test_bedrock_apk_with_lepton_only(self):
        downloads = self.home / "Downloads"
        downloads.mkdir()
        apk = downloads / "com.mojang.minecraftpe-1.21.80.apk"
        apk.write_bytes(b"apk")
        lepton = Runner(
            id="lepton-steam", name="Lepton", type="lepton", binary=Path("/lepton/lepton"),
        )
        with patch("elowinetool.minecraft.Path.home", return_value=self.home), patch(
            "elowinetool.minecraft.shutil.which", return_value=None
        ):
            entries = detect_minecraft(self.settings, [self.native, lepton])
        bedrock = [entry for entry in entries if entry.edition == "Bedrock"]
        self.assertEqual(len(bedrock), 1)
        self.assertEqual(bedrock[0].source, "android-apk")
        self.assertEqual(bedrock[0].runner_id, "lepton-steam")
        self.assertEqual(bedrock[0].apk, apk)

    def test_windows_bedrock_in_wine_prefix(self):
        prefix = self.home / ".wine/drive_c/Program Files/WindowsApps/Minecraft.Windows.exe"
        prefix.parent.mkdir(parents=True)
        prefix.write_bytes(b"exe")
        wine = Runner(id="wine-system", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
        with patch("elowinetool.minecraft.Path.home", return_value=self.home), patch(
            "elowinetool.minecraft.shutil.which", return_value=None
        ):
            entries = detect_minecraft(self.settings, [self.native, wine])
        bedrock = [entry for entry in entries if entry.edition == "Bedrock"]
        self.assertEqual(len(bedrock), 1)
        self.assertEqual(bedrock[0].source, "windows-wine")
        self.assertEqual(bedrock[0].runner_id, "wine-system")
        self.assertEqual(bedrock[0].exe, prefix)

    def test_import_creates_separate_game_per_java_version(self):
        for version in ("26.3", "26.4-pre-1"):
            version_dir = self.home / f".minecraft/versions/{version}"
            version_dir.mkdir(parents=True)
            (version_dir / f"{version}.json").write_text(
                f'{{"id": "{version}", "type": "release"}}', encoding="utf-8"
            )
        store, (created, updated) = self._import({"minecraft-launcher": "minecraft-launcher"})
        self.assertEqual((created, updated), (2, 0))
        games = list(store.games().values())
        self.assertEqual(len(games), 2)
        self.assertEqual(
            {game["minecraft_version"] for game in games},
            {"26.3", "26.4-pre-1"},
        )

    def test_extra_minecraft_paths_detect_java_version(self):
        custom = self.root / "custom-minecraft"
        version_dir = custom / "versions/24.1"
        version_dir.mkdir(parents=True)
        (version_dir / "24.1.json").write_text(
            '{"id": "24.1", "type": "release"}', encoding="utf-8"
        )
        self.settings.set("extra_minecraft_paths", [str(custom)])
        entries = self._detect({"minecraft-launcher": "minecraft-launcher"})
        java = [entry for entry in entries if entry.edition == "Java"]
        self.assertEqual(len(java), 1)
        self.assertEqual(java[0].version, "24.1")
        self.assertIn(custom, java[0].path.parents)

    def test_imported_java_game_builds_native_command(self):
        version_dir = self.home / ".minecraft/versions/1.21.10"
        version_dir.mkdir(parents=True)
        (version_dir / "1.21.10.json").write_text(
            '{"id": "1.21.10", "type": "release"}', encoding="utf-8"
        )
        launcher = self.bin / "minecraft-launcher"
        launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        launcher.chmod(0o755)
        store, (created, _) = self._import({"minecraft-launcher": "minecraft-launcher"})
        self.assertEqual(created, 1)
        game = next(iter(store.games().values()))
        argv, _, cwd = build_game_command(game, self.native, None, self.settings, {})
        self.assertEqual(argv, [str(launcher)])
        self.assertEqual(cwd, str(self.home / ".minecraft"))

    def test_import_is_idempotent(self):
        version_dir = self.home / ".minecraft/versions/1.21.10"
        version_dir.mkdir(parents=True)
        (version_dir / "1.21.10.json").write_text(
            '{"id": "1.21.10", "type": "release"}', encoding="utf-8"
        )
        store, (created, updated) = self._import({"minecraft-launcher": "minecraft-launcher"})
        self.assertEqual((created, updated), (1, 0))
        game = next(iter(store.games().values()))
        self.assertEqual(game["source"], "minecraft")
        self.assertEqual(game["runner_id"], "native-linux")
        self.assertEqual(game["minecraft_edition"], "Java")
        self.assertEqual(game["minecraft_version"], "1.21.10")
        store2, (created2, updated2) = self._import({"minecraft-launcher": "minecraft-launcher"})
        self.assertEqual((created2, updated2), (0, 1))
        self.assertEqual(len(store2.games()), 1)

    def test_reimport_preserves_user_edits(self):
        version_dir = self.home / ".minecraft/versions/1.21.10"
        version_dir.mkdir(parents=True)
        (version_dir / "1.21.10.json").write_text(
            '{"id": "1.21.10", "type": "release"}', encoding="utf-8"
        )
        store, _ = self._import({"minecraft-launcher": "minecraft-launcher"})
        game_id = next(iter(store.games()))
        store.update_game(game_id, {
            "name": "My Java build", "args": "-custom", "notes": "My own notes",
        })

        store2, _ = self._import({"minecraft-launcher": "minecraft-launcher"})
        game = store2.get_game(game_id)
        self.assertEqual(game["name"], "My Java build")
        self.assertEqual(game["args"], "-custom")
        self.assertEqual(game["notes"], "My own notes")
        self.assertEqual(game["minecraft_version"], "1.21.10")


class TestRobustness(unittest.TestCase):
    def test_stray_vdf_braces_do_not_truncate_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "broken.vdf"
            file.write_text(
                '"root" { "appid" "123" } } "tail" "2"', encoding="utf-8"
            )
            data = parse_vdf(file)
            self.assertEqual(data["root"]["appid"], "123")
            self.assertEqual(data["tail"], "2")

    def test_strict_json_preserves_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(EWTError):
                read_json(path, {}, strict=True)
            backups = list(path.parent.glob("state.json.corrupt-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), "{not json")

    def test_store_assigns_unique_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(Paths(root / "config", root / "data"))
            first = store.add_game(make_game("Game", exe="/games/game.exe"))
            second = store.add_game(make_game("Game", exe="/games/other.exe"))
            self.assertEqual(first, "game")
            self.assertEqual(second, "game-2")

    def test_failed_prefix_initialization_is_not_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            settings = Settings(paths)
            store = Store(paths)
            runner = Runner(
                id="wine-system", name="System Wine", type="wine",
                binary=Path("/usr/bin/wine"),
            )
            failed = SimpleNamespace(returncode=3, stdout="", stderr="wineboot failed")
            with patch("elowinetool.prefixes.run_prefix_tool", return_value=failed):
                with self.assertRaisesRegex(EWTError, "Failed to initialize prefix"):
                    create_prefix(
                        "Broken", store, settings, paths, [runner],
                        path=str(root / "prefix"),
                    )
            self.assertEqual(store.prefixes(), {})
            self.assertFalse((root / "prefix").exists())

    def test_explicit_missing_import_directories_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            store = Store(paths)
            settings = Settings(paths)
            missing = root / "does-not-exist"
            waydroid = Runner(
                id="waydroid", name="Waydroid", type="waydroid",
                binary=Path("/usr/bin/waydroid"),
            )

            with self.assertRaisesRegex(EWTError, "Directory not found"):
                import_roms(store, settings, [], [missing], strict=True)
            with self.assertRaisesRegex(EWTError, "Directory not found"):
                import_apks(store, settings, [waydroid], [missing], strict=True)
            self.assertEqual(store.games(), {})

    def test_lutris_cache_invalidates_on_config_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            configs = home / ".local/share/lutris/games"
            configs.mkdir(parents=True)
            config = configs / "demo.yml"
            config.write_text("game:\n  name: Demo\ngame_slug: demo\n", encoding="utf-8")
            clear_launcher_caches()
            try:
                with patch("elowinetool.launchers.Path.home", return_value=home):
                    self.assertEqual(_lutris_records()[0]["name"], "Demo")
                    config.write_text("game:\n  name: Renamed\ngame_slug: demo\n", encoding="utf-8")
                    self.assertEqual(_lutris_records()[0]["name"], "Renamed")
            finally:
                clear_launcher_caches()

    def test_desktop_entry_uses_supported_subcommand(self):
        from elowinetool.cli import create_desktop_entry

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.desktop_dir.mkdir(parents=True, exist_ok=True)
            with patch(
                "elowinetool.cli.desktop_launcher_command",
                return_value=("/opt/ewt/bin/ewt",),
            ):
                entry = create_desktop_entry({"id": "demo", "name": "Demo"}, paths)
            text = entry.read_text(encoding="utf-8")
            self.assertIn("Exec=/opt/ewt/bin/ewt games launch demo", text)
            self.assertIn("TryExec=/opt/ewt/bin/ewt", text)
            self.assertIn("Name=Demo", text)


class TestDesktopEntries(unittest.TestCase):
    def test_bulk_plan_previews_and_creates_only_missing_entries(self):
        from elowinetool.desktop_entries import apply_plan, build_plan, describe_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            games = [
                make_game("Demo", source="manual"),
                make_game("Owned Only", source="steam-owned", installed=False),
            ]
            plan = build_plan(
                games, paths, desktop_files=[],
                launcher=("/opt/ewt/bin/ewt",),
            )
            preview = describe_plan(plan, dry_run=True)
            self.assertIn("dry run", preview)
            self.assertIn("CREATE Demo", preview)
            self.assertIn("SKIP Owned Only", preview)
            self.assertFalse((paths.desktop_dir / "ewt-demo.desktop").exists())

            created = apply_plan(plan)
            self.assertEqual([path.name for path in created], ["ewt-demo.desktop"])
            text = created[0].read_text(encoding="utf-8")
            self.assertIn("Exec=/opt/ewt/bin/ewt games launch demo", text)
            self.assertIn("TryExec=/opt/ewt/bin/ewt", text)
            self.assertFalse((paths.desktop_dir / "ewt-owned-only.desktop").exists())

    def test_steam_desktop_entry_is_detected_by_app_id(self):
        from elowinetool.desktop_entries import build_plan, load_desktop_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            existing = paths.desktop_dir / "Beat Saber.desktop"
            existing.write_text(
                "[Desktop Entry]\nName=Beat Saber\nExec=steam steam://rungameid/620980\n",
                encoding="utf-8",
            )
            game = make_game("Beat Saber", source="steam", steam_appid="620980")
            plan = build_plan(
                [game], paths,
                desktop_files=load_desktop_files([paths.desktop_dir]),
            )
            self.assertEqual(plan[0].action, "skip-source")
            self.assertEqual(plan[0].existing_entry, existing)
            self.assertIn("620980", plan[0].reason)

    def test_lutris_desktop_entry_is_detected_by_uri(self):
        from elowinetool.desktop_entries import build_plan, load_desktop_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            existing = paths.desktop_dir / "net.lutris.unbound.desktop"
            existing.write_text(
                "[Desktop Entry]\nName=Need for Speed Unbound\n"
                "Exec=env LUTRIS_SKIP_INIT=1 lutris lutris:rungameid/2\n",
                encoding="utf-8",
            )
            game = make_game(
                "Need for Speed Unbound", source="lutris",
                launch_command=["/usr/bin/lutris", "lutris:rungameid/2"],
            )
            plan = build_plan(
                [game], paths,
                desktop_files=load_desktop_files([paths.desktop_dir]),
            )
            self.assertEqual(plan[0].action, "skip-source")
            self.assertIn("game ID 2", plan[0].reason)

    def test_lutris_id_prefix_does_not_match_another_id(self):
        from elowinetool.desktop_entries import build_plan, load_desktop_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            (paths.desktop_dir / "Distance.desktop").write_text(
                "[Desktop Entry]\nName=Distance\nExec=steam steam://rungameid/233610\n",
                encoding="utf-8",
            )
            game = make_game(
                "Need for Speed Unbound", source="lutris",
                launch_command=["/usr/bin/lutris", "lutris:rungameid/2"],
            )
            plan = build_plan(
                [game], paths,
                desktop_files=load_desktop_files([paths.desktop_dir]),
            )
            self.assertEqual(plan[0].action, "create")

    def test_bare_app_id_does_not_match_a_non_steam_entry(self):
        from elowinetool.desktop_entries import build_plan, load_desktop_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            (paths.desktop_dir / "net.lutris.ea-app-1.desktop").write_text(
                "[Desktop Entry]\nName=EA App\nExec=lutris lutris:rungameid/1\n",
                encoding="utf-8",
            )
            game = make_game("Different Game", source="steam", steam_appid="1")
            plan = build_plan(
                [game], paths,
                desktop_files=load_desktop_files([paths.desktop_dir]),
            )
            self.assertEqual(plan[0].action, "create")

    def test_existing_elo_desktop_entry_is_skipped(self):
        from elowinetool.desktop_entries import apply_plan, build_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            existing = paths.desktop_dir / "ewt-demo.desktop"
            original = "[Desktop Entry]\nName=Demo\nExec=/opt/ewt/bin/ewt games launch demo\n"
            existing.write_text(original, encoding="utf-8")
            plan = build_plan(
                [make_game("Demo")], paths, desktop_files=[],
                launcher=("/opt/ewt/bin/ewt",),
            )
            self.assertEqual(plan[0].action, "skip-ewt")
            self.assertEqual(apply_plan(plan), [])
            self.assertEqual(existing.read_text(encoding="utf-8"), original)

    def test_stale_elo_entry_is_backed_up_and_refreshed(self):
        from elowinetool.desktop_entries import (
            apply_plan, build_plan, describe_plan, load_desktop_files,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            existing = paths.desktop_dir / "ewt-demo.desktop"
            original = "[Desktop Entry]\nName=Demo\nExec=ewt games launch demo\n"
            existing.write_text(original, encoding="utf-8")
            plan = build_plan(
                [make_game("Demo")], paths,
                desktop_files=load_desktop_files([paths.desktop_dir]),
                launcher=("/opt/ewt/bin/ewt",),
            )
            self.assertEqual(plan[0].action, "update")
            self.assertIn("UPDATE Demo", describe_plan(plan, dry_run=True))
            self.assertIn("backup:", describe_plan(plan, dry_run=True))

            written = apply_plan(plan)
            self.assertEqual(written, [existing])
            refreshed = existing.read_text(encoding="utf-8")
            self.assertIn("Exec=/opt/ewt/bin/ewt games launch demo", refreshed)
            self.assertIn("TryExec=/opt/ewt/bin/ewt", refreshed)
            backups = list(paths.desktop_dir.glob("ewt-demo.desktop.ewt-*.bak"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding="utf-8"), original)

    def test_launcher_command_prefers_installed_entry(self):
        from elowinetool.desktop_entries import launcher_command, load_desktop_files

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "elowinetool.desktop").write_text(
                "[Desktop Entry]\nName=EloWineTool\nExec=/opt/ewt/bin/ewt gui\n"
                "TryExec=ewt\n",
                encoding="utf-8",
            )
            with patch(
                "elowinetool.desktop_entries.shutil.which",
                return_value="/usr/bin/ewt",
            ):
                self.assertEqual(
                    launcher_command(load_desktop_files([directory])),
                    ("/opt/ewt/bin/ewt",),
                )

    def test_launcher_command_falls_back_to_an_absolute_path(self):
        from elowinetool.desktop_entries import launcher_command

        with patch("elowinetool.desktop_entries.shutil.which", return_value="/usr/bin/ewt"):
            self.assertEqual(launcher_command([]), ("/usr/bin/ewt",))

    def test_desktop_all_parser_flags(self):
        args = build_parser().parse_args(["games", "desktop", "--all", "--dry-run"])
        self.assertTrue(args.all)
        self.assertTrue(args.dry_run)
        self.assertIsNone(args.id)


class TestConfigBridge(unittest.TestCase):
    def test_preview_backup_and_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.txt"
            original = "one\ntwo\n"
            path.write_text(original, encoding="utf-8")
            path.chmod(0o600)
            change = FileChange(path, original, "one\nthree\n", label="Example")
            preview = preview_changes([change])
            self.assertIn("--- a/config.txt", preview)
            self.assertIn("+three", preview)

            seen: list[str] = []

            def confirm(text: str) -> bool:
                seen.append(text)
                return True

            report = apply_changes([change], confirm=confirm, log=lambda _: None)
            self.assertEqual(path.read_text(encoding="utf-8"), "one\nthree\n")
            self.assertEqual(seen, [preview])
            self.assertEqual(len(report.backups), 1)
            self.assertEqual(report.backups[0].read_text(encoding="utf-8"), original)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_cancel_keeps_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.txt"
            path.write_text("original\n", encoding="utf-8")
            change = FileChange(path, "original\n", "changed\n")
            report = apply_changes([change], confirm=lambda _: False, log=lambda _: None)
            self.assertTrue(report.cancelled)
            self.assertEqual(path.read_text(encoding="utf-8"), "original\n")
            self.assertEqual(list(Path(tmp).glob("*.bak")), [])

    def test_conflicting_changes_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.txt"
            changes = [
                FileChange(path, "old\n", "first\n"),
                FileChange(path, "different\n", "second\n"),
            ]
            with self.assertRaisesRegex(EWTError, "Conflicting changes"):
                preview_changes(changes)


class TestWinetricksBrowser(unittest.TestCase):
    def test_parse_verb_list_and_normalize(self):
        text = (
            "===== apps =====\n"
            "7zip                     7-Zip 24.09 (Igor Pavlov, 2024) [downloadable]\n"
            "===== dlls =====\n"
            "d3dx9                     DirectX 9 runtime\n"
        )
        verbs = parse_verb_list(text)
        self.assertEqual(
            [(verb.id, verb.category, verb.downloadable) for verb in verbs],
            [("7zip", "apps", True), ("d3dx9", "dlls", False)],
        )
        self.assertEqual(verbs[0].description, "7-Zip 24.09 (Igor Pavlov, 2024)")
        self.assertEqual(
            normalize_verbs(["d3dx9, dxvk", "d3dx9"]), ["d3dx9", "dxvk"],
        )
        with self.assertRaisesRegex(EWTError, "at least one"):
            normalize_verbs(["", "  "])

    def test_saved_set_and_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(Path(tmp) / "config", Path(tmp) / "data")
            store = Store(paths)
            record = save_verb_set(store, "DX", ["d3dx9", "dxvk", "d3dx9"])
            self.assertEqual(record["verbs"], ["d3dx9", "dxvk"])
            self.assertEqual(Store(paths).get_verb_set(record["id"])["name"], "DX")

            prefix = {
                "id": "p", "name": "p", "path": str(Path(tmp) / "prefix"),
                "arch": "win64",
            }
            preview = describe_verb_apply(prefix, ["d3dx9"], "/usr/bin/winetricks")
            self.assertIn("WINEPREFIX=", preview)
            self.assertIn("/usr/bin/winetricks d3dx9", preview)


class TestPrefixSettings(unittest.TestCase):
    def test_prefix_config_round_trip_and_environment(self):
        values = {
            "windows_version": "win10",
            "dll_overrides": "d3d9=n,b",
            "renderer": "gl",
            "audio": "pulse",
            "fsync": "fsync",
            "dxvk": True,
            "vkd3d": False,
            "virtual_desktop": "1280x720",
            "env": "FOO=bar\nBAZ=qux",
            "notes": "test",
        }
        stored = build_prefix_changes(values)
        prefix = {"id": "p", "name": "p", "path": "/tmp/p", **stored}
        self.assertEqual(prefix_config(prefix)["windows_version"], "win10")
        self.assertEqual(prefix_config_values(prefix)["env"], "FOO=bar\nBAZ=qux")
        env = prefix_config_env(prefix)
        self.assertEqual(env["WINEDLLOVERRIDES"], "d3d9=n,b")
        self.assertEqual(env["WINEFSYNC"], "1")
        self.assertEqual(env["WINEESYNC"], "0")
        self.assertEqual(env["FOO"], "bar")
        self.assertEqual(
            parse_prefix_edits(["windows_version=win7", "dxvk=true", "env=A=1"]),
            {"windows_version": "win7", "dxvk": True, "env": {"A": "1"}},
        )

    def test_prefix_environment_reaches_wine_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            settings = Settings(paths)
            runner = Runner(id="wine-test", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
            (root / "game.exe").write_bytes(b"exe")
            game = {"name": "Game", "exe": str(root / "game.exe"), "args": "", "env": {}}
            prefix = {
                "id": "p", "name": "p", "path": str(root / "prefix"), "arch": "win64",
                "config": {"env": {"EWT_TEST": "1"}},
            }
            _, env, _ = build_game_command(game, runner, prefix, settings, {})
            self.assertEqual(env["EWT_TEST"], "1")


class TestLutrisConfigBridge(unittest.TestCase):
    def _write_config(self, home: Path) -> Path:
        config_dir = home / ".local/share/lutris/games"
        config_dir.mkdir(parents=True, exist_ok=True)
        path = config_dir / "test.yml"
        path.write_text(
            "runner: wine\n"
            "game:\n"
            "  name: Test Game\n"
            "  exe: /tmp/game.exe\n"
            "  args: ''\n"
            "wine:\n"
            "  version: wine-test\n"
            "  dxvk: true\n"
            "  env:\n"
            "    FOO: bar\n",
            encoding="utf-8",
        )
        return path

    def test_inspect_preview_cancel_and_back_up_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            path = self._write_config(home)
            original = path.read_text(encoding="utf-8")
            with patch.dict(os.environ, {"HOME": str(home)}):
                clear_launcher_caches()
                entries = list_lutris_configs()
                self.assertEqual(len(entries), 1)
                entry = find_lutris_config("test game")
                info = describe_lutris_config(entry)
                self.assertEqual(info["wine_version"], "wine-test")
                self.assertIs(info["dxvk"], True)
                self.assertEqual(info["env"], {"FOO": "bar"})

                preview = preview_changes([
                    propose_lutris_change(entry, {"dxvk": False}),
                ])
                self.assertIn("-  dxvk: true", preview)
                self.assertIn("+  dxvk: false", preview)

                cancelled = apply_lutris_config(
                    entry, {"dxvk": False}, confirm=lambda _: False,
                    log=lambda _: None,
                )
                self.assertTrue(cancelled.cancelled)
                self.assertEqual(path.read_text(encoding="utf-8"), original)

                path.chmod(0o640)
                report = apply_lutris_config(
                    entry, {"dxvk": False}, confirm=lambda _: True,
                    log=lambda _: None,
                )
                self.assertEqual(report.updated, [path])
                self.assertEqual(len(report.backups), 1)
                self.assertIn("dxvk: false", path.read_text(encoding="utf-8"))
                self.assertIn("runner: wine", path.read_text(encoding="utf-8"))
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_parse_edits(self):
        self.assertEqual(
            parse_lutris_edits([
                "dxvk=false", "wine_version=GE-Proton", "env=FOO=baz\nBAR=2",
                "exe=/tmp/game.exe",
            ]),
            {
                "dxvk": False, "wine_version": "GE-Proton",
                "env": {"FOO": "baz", "BAR": "2"}, "exe": "/tmp/game.exe",
            },
        )
        with self.assertRaisesRegex(EWTError, "Unknown Lutris config field"):
            parse_lutris_edits(["nonsense=1"])

    def test_cli_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            path = self._write_config(home)
            before = path.read_text(encoding="utf-8")
            emitted: list[dict[str, Any]] = []
            ctx = SimpleNamespace(emit=lambda data, _text: emitted.append(data))
            args = SimpleNamespace(
                action="edit", id="test game", values=["dxvk=false"], dry_run=True,
            )
            with patch.dict(os.environ, {"HOME": str(home)}):
                clear_launcher_caches()
                cmd_lutris(args, ctx)
            self.assertEqual(path.read_text(encoding="utf-8"), before)
            self.assertIn("-  dxvk: true", emitted[0]["preview"])


class TestLauncherConfigViews(unittest.TestCase):
    def test_read_only_views_summarize_bottles_heroic_and_lutris(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            bottle = home / ".local/share/bottles/bottles/test/bottle.yml"
            bottle.parent.mkdir(parents=True)
            bottle.write_text(
                "Name: Test Bottle\nRunner: sys-wine-9.0\nArch: win64\n",
                encoding="utf-8",
            )
            heroic = home / ".config/heroic/config.json"
            heroic.parent.mkdir(parents=True)
            heroic.write_text(
                '{"defaultSettings": {"defaultInstallPath": "/games", "winePrefix": "/pfx"}}',
                encoding="utf-8",
            )
            config_dir = home / ".local/share/lutris/games"
            config_dir.mkdir(parents=True)
            (config_dir / "test.yml").write_text(
                "runner: wine\ngame:\n  name: Lutris Game\n  exe: /tmp/game.exe\n",
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"HOME": str(home)}):
                clear_launcher_caches()
                found = launcher_config_views()
            names = {view.launcher for view in found}
            self.assertTrue({"bottles", "heroic", "lutris"}.issubset(names))
            bottle_view = next(view for view in found if view.launcher == "bottles")
            self.assertIn("runner: sys-wine-9.0", describe_view(bottle_view))
            heroic_view = next(view for view in found if view.launcher == "heroic")
            self.assertEqual(heroic_view.data["install_path"], "/games")


class TestSteamConfigBridge(unittest.TestCase):
    def _write_config(self, root: Path) -> Path:
        config = root / "userdata/123/config/localconfig.vdf"
        config.parent.mkdir(parents=True)
        config.write_text(
            '"UserLocalConfigStore"\n'
            '{\n'
            '\t"Software"\n'
            '\t{\n'
            '\t\t"Valve"\n'
            '\t\t{\n'
            '\t\t\t"Steam"\n'
            '\t\t\t{\n'
            '\t\t\t\t"apps"\n'
            '\t\t\t\t{\n'
            '\t\t\t\t\t"221640"\n'
            '\t\t\t\t\t{\n'
            '\t\t\t\t\t\t"LastPlayed" "1"\n'
            '\t\t\t\t\t}\n'
            '\t\t\t\t\t"221641"\n'
            '\t\t\t\t\t{\n'
            '\t\t\t\t\t\t"LastPlayed" "2"\n'
            '\t\t\t\t\t}\n'
            '\t\t\t\t}\n'
            '\t\t\t}\n'
            '\t\t}\n'
            '\t}\n'
            '}\n',
            encoding="utf-8",
        )
        return config

    def test_backed_up_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "steam"
            config = self._write_config(root)
            changes = propose_changes("221640", "-windowed", [root])
            self.assertEqual(len(changes), 1)
            report = apply_options(
                "221640", "-windowed", confirm=lambda _: True, roots=[root],
                log=lambda _: None,
            )
            self.assertEqual(report.updated, [config])
            self.assertEqual(len(report.backups), 1)
            self.assertEqual(steam_launch_options([root])["221640"], "-windowed")

    def test_mapping_updates_multiple_apps_with_one_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "steam"
            config = self._write_config(root)
            changes = propose_mapping_changes(
                {"221640": "-a", "221641": "-b"}, [root],
            )
            self.assertEqual(len(changes), 1)
            report = apply_changes(changes, confirm=lambda _: True, log=lambda _: None)
            self.assertEqual(report.updated, [config])
            self.assertEqual(len(report.backups), 1)
            options = steam_launch_options([root])
            self.assertEqual(options["221640"], "-a")
            self.assertEqual(options["221641"], "-b")


class TestPrefixHealth(unittest.TestCase):
    """Health checks are read-only and report useful prefix state."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "config", self.root / "data")
        self.store = Store(self.paths)
        self.runner = Runner(
            id="wine-test", name="Wine", type="wine", version="9.0",
            binary=Path("/usr/bin/wine"),
        )
        self.prefix_dir = self.root / "prefixes" / "main"
        (self.prefix_dir / "drive_c" / "windows" / "system32").mkdir(parents=True)
        (self.prefix_dir / "drive_c" / "windows" / "syswow64").mkdir()
        (self.prefix_dir / "dosdevices").mkdir()
        (self.prefix_dir / "dosdevices" / "c:").symlink_to("../drive_c")
        (self.prefix_dir / "dosdevices" / "z:").symlink_to("/")
        self.prefix = {
            "id": "main", "name": "Main", "path": str(self.prefix_dir), "arch": "win64",
            "runner_id": "wine-test",
            "config": {"dll_overrides": "dinput8=n,b", "env": {"WINEDEBUG": "-all"}},
        }
        self.store.add_prefix(dict(self.prefix))

    def tearDown(self):
        self.tmp.cleanup()

    def _check(self, report, check_id):
        return next(item for item in report["checks"] if item["id"] == check_id)

    def test_healthy_prefix_reports_ok_with_details(self):
        report = collect_health(self.prefix, [self.runner], self.paths.desktop_dir)
        by_id = {item["id"]: item for item in report["checks"]}
        self.assertEqual(by_id["directory"]["status"], OK)
        self.assertEqual(by_id["drive_c"]["status"], OK)
        self.assertEqual(by_id["architecture"]["status"], OK)
        self.assertEqual(by_id["runner"]["status"], OK)
        self.assertIn("Wine 9.0", by_id["runner"]["detail"])
        self.assertIn("dinput8=n,b", by_id["overrides"]["detail"])
        self.assertIn("WINEDEBUG=-all", by_id["env"]["detail"])
        self.assertIn("C:, Z:", by_id["drives"]["detail"])
        self.assertEqual(report["status"], OK)
        self.assertEqual(report["summary"]["error"], 0)

    def test_missing_directory_reports_error_without_creating_it(self):
        prefix = dict(self.prefix, path=str(self.root / "gone"))
        report = collect_health(prefix, [self.runner], self.paths.desktop_dir)
        self.assertEqual(self._check(report, "directory")["status"], ERROR)
        self.assertEqual(report["status"], ERROR)
        self.assertFalse((self.root / "gone").exists())

    def test_missing_runner_and_uninitialized_prefix_are_warnings(self):
        prefix = dict(self.prefix, runner_id="missing", path=str(self.root / "empty"))
        (self.root / "empty").mkdir()
        report = collect_health(prefix, [self.runner], self.paths.desktop_dir)
        self.assertEqual(self._check(report, "runner")["status"], ERROR)
        self.assertEqual(self._check(report, "drive_c")["status"], WARNING)

    def test_external_prefix_is_not_modified(self):
        prefix = dict(self.prefix, external=True)
        before = {p.name for p in self.prefix_dir.rglob("*")}
        report = collect_health(prefix, [self.runner], self.paths.desktop_dir)
        self.assertEqual(self._check(report, "directory")["status"], INFO)
        self.assertIn("Externally owned", self._check(report, "directory")["detail"])
        after = {p.name for p in self.prefix_dir.rglob("*")}
        self.assertEqual(before, after)

    def test_broken_shortcut_is_reported(self):
        entry = self.paths.desktop_dir / "ewt-main-demo.desktop"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(
            "[Desktop Entry]\nExec=ewt prefixes run main /does/not/exist.exe\n",
            encoding="utf-8",
        )
        report = collect_health(self.prefix, [self.runner], self.paths.desktop_dir)
        self.assertEqual(self._check(report, "shortcuts")["status"], WARNING)
        self.assertIn("ewt-main-demo.desktop", self._check(report, "shortcuts")["detail"])

    def test_describe_health_renders_summary(self):
        report = collect_health(self.prefix, [self.runner], self.paths.desktop_dir)
        text = describe_health(report)
        self.assertIn("Prefix: Main", text)
        self.assertIn("Status: ok", text)
        self.assertIn("[OK] Runner: Wine 9.0", text)

    def test_human_size(self):
        self.assertEqual(human_size(512), "512 B")
        self.assertEqual(human_size(2048), "2.0 KiB")


class TestPrefixTemplates(unittest.TestCase):
    """Templates save/apply managed prefix metadata; clone never crosses ownership."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "config", self.root / "data")
        self.settings = Settings(self.paths)
        self.store = Store(self.paths)
        self.prefix_dir = self.root / "prefixes" / "main"
        self.prefix_dir.mkdir(parents=True)
        self.prefix = {
            "id": "main", "name": "Main", "path": str(self.prefix_dir), "arch": "win64",
            "runner_id": "wine-test",
            "config": {
                "windows_version": "win10", "dxvk": True,
                "dll_overrides": "dinput8=n,b", "renderer": "vulkan",
            },
        }
        self.store.add_prefix(dict(self.prefix))

    def tearDown(self):
        self.tmp.cleanup()

    def test_external_prefix_is_rejected(self):
        external = {"id": "steam", "name": "Steam prefix", "path": "/x", "external": True}
        with self.assertRaisesRegex(EWTError, "owned by Steam or a launcher"):
            require_managed(external)
        with self.assertRaises(EWTError):
            template_from_prefix(self.store, "T", external)
        with self.assertRaises(EWTError):
            clone_prefix(self.store, "steam2", "Copy", self.settings)

    def test_save_apply_round_trip(self):
        record = template_from_prefix(self.store, "Main profile", self.prefix)
        self.assertEqual(record["arch"], "win64")
        self.assertEqual(record["config"]["windows_version"], "win10")
        self.assertTrue(record["config"]["dxvk"])

        target_dir = self.root / "prefixes" / "target"
        target_dir.mkdir(parents=True)
        self.store.add_prefix({
            "id": "target", "name": "Target", "path": str(target_dir), "arch": "win32",
            "config": {"windows_version": "win7"},
        })
        result = apply_template(self.store, "target", record["id"])
        target = result["prefix"]
        self.assertEqual(target["arch"], "win64")
        self.assertEqual(target["config"]["windows_version"], "win10")
        self.assertTrue(target["config"]["dxvk"])

    def test_saved_verb_set_is_included(self):
        self.store.add_verb_set({"name": "Deps", "verbs": ["vcrun2022", "corefonts"]})
        set_id = next(iter(self.store.verb_sets()))
        record = template_from_prefix(
            self.store, "With verbs", self.prefix, verbs=["dxvk"], verb_set_id=set_id,
        )
        self.assertEqual(
            sorted(template_verbs(self.store, record)),
            sorted(["dxvk", "vcrun2022", "corefonts"]),
        )

    def test_describe_apply_lists_verbs_without_installing(self):
        self.store.add_verb_set({"name": "Deps", "verbs": ["corefonts"]})
        set_id = next(iter(self.store.verb_sets()))
        record = template_from_prefix(self.store, "T", self.prefix, verb_set_id=set_id)
        preview = describe_template_apply(
            self.prefix, record, template_verbs(self.store, record), "/usr/bin/winetricks",
        )
        self.assertIn("Pending winetricks verbs", preview)
        self.assertIn("corefonts", preview)
        self.assertIn("not applied by this action", preview)
        self.assertEqual(self.store.prefixes()["main"]["config"]["dxvk"], True)

    def test_clone_is_metadata_only_and_unique(self):
        clone = clone_prefix(self.store, "main", "Main copy", self.settings)
        self.assertEqual(clone["cloned_from"], "main")
        self.assertEqual(clone["arch"], "win64")
        self.assertEqual(clone["config"]["windows_version"], "win10")
        self.assertFalse((self.root / "prefixes" / slugify(clone["name"])).exists())
        self.assertNotEqual(clone["id"], "main")
        with self.assertRaisesRegex(EWTError, "already exists"):
            clone_prefix(self.store, "main", "Main copy", self.settings)


class TestPrefixRun(unittest.TestCase):
    """Arbitrary EXE launch and shortcut creation stay inside managed prefixes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "config", self.root / "data")
        self.settings = Settings(self.paths)
        self.runner = Runner(id="wine-test", name="Wine", type="wine", binary=Path("/usr/bin/wine"))
        self.prefix_dir = self.root / "prefixes" / "main"
        self.prefix_dir.mkdir(parents=True)
        self.exe = self.root / "game.exe"
        self.exe.write_text("not a real exe", encoding="utf-8")
        self.prefix = {
            "id": "main", "name": "Main", "path": str(self.prefix_dir), "arch": "win64",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_synthetic_game_requires_existing_executable(self):
        game = synthetic_game(str(self.exe), "--flag", "Demo")
        self.assertEqual(game["exe"], str(self.exe))
        self.assertEqual(game["args"], "--flag")
        self.assertEqual(game["name"], "Demo")
        with self.assertRaisesRegex(EWTError, "Executable not found"):
            synthetic_game(str(self.root / "missing.exe"))

    def test_describe_run_shows_command_without_launching(self):
        preview = describe_run(
            str(self.exe), "--flag", self.runner, self.prefix, self.settings, {},
        )
        self.assertIn("wine", preview)
        self.assertIn("game.exe", preview)
        self.assertIn("WINEPREFIX", preview)

    def test_run_exe_dry_run_returns_none(self):
        result = run_exe(
            str(self.exe), "", self.runner, self.prefix, self.settings, self.paths, {},
            dry_run=True, log_callback=lambda _: None,
        )
        self.assertIsNone(result)

    def test_external_prefix_is_rejected(self):
        external = dict(self.prefix, external=True)
        with self.assertRaisesRegex(EWTError, "owned by Steam or a launcher"):
            describe_run(str(self.exe), "", self.runner, external, self.settings, {})
        with self.assertRaises(EWTError):
            create_shortcut("Demo", str(self.exe), "", external, "wine-test", self.paths)

    def test_shortcut_writes_desktop_entry(self):
        path = create_shortcut(
            "Demo", str(self.exe), "--flag", self.prefix, "wine-test", self.paths,
        )
        text = path.read_text(encoding="utf-8")
        self.assertEqual(path.name, "ewt-main-demo.desktop")
        self.assertIn("Name=Demo", text)
        self.assertIn("ewt prefixes run main", text)
        self.assertIn("--flag", text)


class TestSettingsIsolation(unittest.TestCase):
    def test_nested_defaults_are_not_shared_between_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            first = Settings(paths)
            second = Settings(paths)
            first.set("preferences.dxvk_hud", "fps")
            self.assertEqual(second.get("preferences.dxvk_hud"), "")


class _Tier2Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.paths = Paths(self.root / "config", self.root / "data")
        self.store = Store(self.paths)
        self.settings = Settings(self.paths)
        self.store.save()
        self.settings.save()
        self.prefix_dir = self.root / "prefixes" / "main"
        (self.prefix_dir / "drive_c" / "windows" / "system32").mkdir(parents=True)
        (self.prefix_dir / "dosdevices").mkdir()
        (self.prefix_dir / "dosdevices" / "c:").symlink_to("../drive_c")
        self.prefix = {
            "id": "main", "name": "Main", "path": str(self.prefix_dir),
            "arch": "win64", "runner_id": "wine-test", "config": {"dxvk": True},
        }
        self.store.add_prefix(dict(self.prefix))

    def tearDown(self):
        self.tmp.cleanup()


class TestProgramInventory(_Tier2Base):
    def test_parses_wine_registry_uninstall_keys(self):
        text = r'''[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Demo]
"DisplayName"="Demo Game"
"DisplayVersion"="1.2"
"InstallLocation"="C:\\Program Files\\Demo"

[Software\\Classes\\Other]
"DisplayName"="Should be ignored"
'''
        records = parse_registry_uninstall(text)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["registry_key"], "Demo")
        self.assertEqual(records[0]["displayname"], "Demo Game")
        self.assertEqual(records[0]["displayversion"], "1.2")

    def test_scan_finds_directory_programs_without_writing(self):
        game_dir = self.prefix_dir / "drive_c" / "Program Files" / "Demo"
        game_dir.mkdir(parents=True)
        (game_dir / "Demo.exe").write_bytes(b"MZ")
        before = {str(item) for item in self.prefix_dir.rglob("*")}
        programs = scan_programs(self.prefix)
        after = {str(item) for item in self.prefix_dir.rglob("*")}
        self.assertEqual(before, after)
        self.assertEqual(len(programs), 1)
        self.assertEqual(programs[0]["name"], "Demo")
        self.assertEqual(programs[0]["source"], "directory")
        self.assertIn("Demo.exe", programs[0]["exe_candidates"][0])
        self.assertIn("Demo", describe_programs(programs))

    def test_program_game_is_unsaved_and_keeps_prefix(self):
        program = {
            "id": "demo", "name": "Demo", "exe_candidates": ["/tmp/Demo.exe"],
            "prefix_id": "main",
        }
        game = program_game(program, self.prefix)
        self.assertEqual(game["source"], "program-inventory")
        self.assertEqual(game["prefix_id"], "main")
        self.assertEqual(game["exe"], "/tmp/Demo.exe")
        self.assertIsNone(self.store.get_game(game["id"]))

    def test_program_without_executable_is_rejected(self):
        with self.assertRaises(ValueError):
            program_game({"name": "Demo", "exe_candidates": []}, self.prefix)


class TestDriveManager(_Tier2Base):
    def test_lists_existing_drive_mappings(self):
        drives = list_drives(self.prefix)
        self.assertEqual({item["letter"] for item in drives}, {"C"})
        self.assertIn("C: ->", describe_drives(drives))

    def test_external_prefix_cannot_be_changed(self):
        with self.assertRaises(EWTError):
            propose_drive_add(dict(self.prefix, external=True), "D", str(self.root))

    def test_c_drive_is_reserved_and_missing_target_is_rejected(self):
        with self.assertRaises(EWTError):
            propose_drive_add(self.prefix, "C", str(self.root))
        with self.assertRaises(EWTError):
            propose_drive_add(self.prefix, "D", str(self.root / "absent"))

    def test_add_and_remove_drive_with_confirmation_and_backup(self):
        target = self.root / "games"
        target.mkdir()
        proposal = propose_drive_add(self.prefix, "D", str(target))
        self.assertIn("Drive D:", describe_drive_change(proposal))
        apply_drive_change(proposal, confirm=lambda _: True, log=lambda _: None)
        link = self.prefix_dir / "dosdevices" / "d:"
        self.assertTrue(link.is_symlink())
        self.assertEqual({item["letter"] for item in list_drives(self.prefix)}, {"C", "D"})
        removal = propose_drive_remove(self.prefix, "D")
        apply_drive_change(removal, confirm=lambda _: True, log=lambda _: None)
        self.assertFalse(link.exists())
        backups = list((self.prefix_dir / "dosdevices").glob("d:.ewt-*.bak"))
        self.assertTrue(backups)

    def test_cancelled_drive_change_writes_nothing(self):
        target = self.root / "games"
        target.mkdir()
        proposal = propose_drive_add(self.prefix, "D", str(target))
        apply_drive_change(proposal, confirm=lambda _: False, log=lambda _: None)
        self.assertFalse((self.prefix_dir / "dosdevices" / "d:").exists())


class TestPrefixBackup(_Tier2Base):
    def _archive(self, target: Path, files: bool = False) -> Path:
        if files:
            (self.prefix_dir / "drive_c" / "notes.txt").write_text("hello", encoding="utf-8")
        result = export_prefix(
            self.prefix, target, include_files=files,
            confirm=lambda _: True, log=lambda _: None,
        )
        self.assertEqual(result["path"], str(target))
        return target

    def test_export_metadata_and_read_archive(self):
        out = self.root / "backups"
        out.mkdir()
        target = self._archive(out / "main.tar.gz")
        info = read_archive(target)
        self.assertEqual(info["marker"]["prefix_id"], "main")
        self.assertEqual(info["files"], [])
        self.assertFalse(info["marker"]["include_files"])
        self.assertIn("metadata only", describe_export(self.prefix, target, False))

    def test_export_with_files_and_restore_moves_old_directory(self):
        out = self.root / "backups"
        out.mkdir()
        target = self._archive(out / "main-files.tar.gz", files=True)
        info = read_archive(target)
        self.assertIn("prefix/drive_c/notes.txt", info["files"])
        (self.prefix_dir / "drive_c" / "old.txt").write_text("old", encoding="utf-8")
        result = restore_prefix(
            info, self.prefix, self.store,
            confirm=lambda _: True, log=lambda _: None,
        )
        self.assertTrue((self.prefix_dir / "drive_c" / "notes.txt").is_file())
        self.assertIsNotNone(result["moved_directory"])
        self.assertTrue(Path(result["moved_directory"]).is_dir())
        self.assertIn("ewt-", Path(result["moved_directory"]).name)

    def test_restore_refuses_external_prefix(self):
        out = self.root / "backups"
        out.mkdir()
        info = read_archive(self._archive(out / "main.tar.gz"))
        with self.assertRaises(EWTError):
            restore_prefix(
                info, dict(self.prefix, external=True), self.store,
                confirm=lambda _: True, log=lambda _: None,
            )

    def test_rejects_backup_inside_repository(self):
        repo_archive = Path(__file__).resolve().parents[1] / "ewt-test-backup.tar.gz"
        with self.assertRaises(EWTError):
            export_prefix(
                self.prefix, repo_archive,
                confirm=lambda _: True, log=lambda _: None,
            )

    def test_rejects_archive_with_traversal_member(self):
        out = self.root / "backups"
        out.mkdir()
        unsafe = out / "unsafe.tar.gz"
        with tarfile.open(unsafe, "w:gz") as archive:
            payload = b'{"format": "elowinetool-prefix-backup", "version": 1}'
            info = tarfile.TarInfo("ewt-backup.json")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
            extra = b"bad"
            member = tarfile.TarInfo("../evil.txt")
            member.size = len(extra)
            archive.addfile(member, io.BytesIO(extra))
        with self.assertRaises(EWTError):
            read_archive(unsafe)


class TestPerformanceProfiles(_Tier2Base):
    def _values(self, **overrides: Any) -> dict[str, Any]:
        values = {
            "dxvk_hud": "fps", "mangohud": True, "vkbasalt": False,
            "fsr": True, "frame_cap": "60", "sync_mode": "fsync",
        }
        values.update(overrides)
        return values

    def test_normalization_rejects_bad_values(self):
        self.assertEqual(
            normalize_performance_profile(self._values())["sync_mode"], "fsync",
        )
        with self.assertRaises(EWTError):
            normalize_performance_profile(self._values(sync_mode="magic"))
        with self.assertRaises(EWTError):
            normalize_performance_profile(self._values(frame_cap="fast"))

    def test_profile_env_and_saving(self):
        env = profile_env(normalize_performance_profile(self._values()))
        self.assertEqual(env["DXVK_HUD"], "fps")
        self.assertEqual(env["DXVK_FRAME_RATE"], "60")
        self.assertEqual(env["WINE_FULLSCREEN_FSR"], "1")
        self.assertEqual(env["WINEFSYNC"], "1")
        record = save_performance_profile(self.settings, "Fast", self._values())
        self.settings.save()
        self.assertEqual(record["name"], "Fast")
        self.assertIn(record["id"], self.settings.get("performance_profiles", {}))

    def test_apply_profile_to_game_creates_backup(self):
        profile = save_performance_profile(self.settings, "Fast", self._values())
        game = make_game("Demo", runner_id="wine-test", exe="/tmp/Demo.exe")
        game_id = self.store.add_game(game)
        result = apply_performance_profile(
            self.settings, profile["id"], self.store, game_id=game_id,
            confirm=lambda _: True, log=lambda _: None,
        )
        self.assertEqual(result["game"], game_id)
        updated = self.store.get_game(game_id)
        self.assertEqual(updated["env"]["DXVK_HUD"], "fps")
        self.assertTrue(updated["wrappers"]["mangohud"])
        backups = list(self.root.glob("data/**/*ewt-*.bak"))
        self.assertTrue(backups)

    def test_apply_profile_globally_updates_preferences(self):
        profile = save_performance_profile(self.settings, "Fast", self._values())
        apply_performance_profile(
            self.settings, profile["id"],
            confirm=lambda _: True, log=lambda _: None,
        )
        self.assertEqual(self.settings.get("preferences.dxvk_hud"), "fps")
        self.assertEqual(self.settings.get("preferences.env.DXVK_HUD"), "fps")

    def test_cancelled_apply_changes_nothing(self):
        profile = save_performance_profile(self.settings, "Fast", self._values())
        result = apply_performance_profile(
            self.settings, profile["id"], confirm=lambda _: False,
        )
        self.assertEqual(result, {})
        self.assertEqual(self.settings.get("preferences.dxvk_hud"), "")


class TestConfigProfiles(_Tier2Base):
    def test_sanitize_removes_secrets_and_paths(self):
        value = {
            "password": "hunter2",
            "notes": "Installed in /home/someone/.wine then C:\\Games\\Demo",
            "nested": {"api_key": "abc", "keep": "yes"},
        }
        clean = sanitize(value, ((str(Path.home()), "<HOME>"),))
        self.assertNotIn("password", clean)
        self.assertNotIn("api_key", clean["nested"])
        self.assertEqual(clean["nested"]["keep"], "yes")
        self.assertNotIn("/home/someone", clean["notes"])

    def test_export_and_read_profile(self):
        profile = create_profile(self.store, self.settings)
        self.assertEqual(profile["format"], "elowinetool-config")
        self.assertEqual(len(profile["prefixes"]), 1)
        out = self.root / "share"
        out.mkdir()
        target = out / "profile.json"
        path = export_profile(profile, target, confirm=lambda _: True, log=lambda _: None)
        loaded = read_profile(path)
        self.assertEqual(loaded["format"], "elowinetool-config")
        self.assertEqual(loaded["prefixes"][0]["name"], "Main")
        self.assertIn("games:", import_preview(loaded, self.store))

    def test_import_is_additive_and_backs_up_state(self):
        profile = create_profile(self.store, self.settings)
        profile["prefixes"].append({"name": "Second", "path": "/tmp/second", "arch": "win64"})
        added = import_profile(
            profile, self.store, self.paths,
            confirm=lambda _: True, log=lambda _: None,
        )
        self.assertEqual(added["prefixes"], 2)
        self.assertIn("main", self.store.prefixes())
        backups = list(self.paths.data.glob("**/*ewt-*.bak"))
        self.assertTrue(backups)

    def test_export_refuses_repository_destination(self):
        profile = create_profile(self.store, self.settings)
        with self.assertRaises(EWTError):
            export_profile(
                profile, Path(__file__).resolve().parents[1] / "ewt-profile.json",
                confirm=lambda _: True,
            )

    def test_rejects_wrong_profile_format(self):
        bad = self.root / "bad.json"
        bad.write_text('{"format": "other", "version": 1}', encoding="utf-8")
        with self.assertRaises(EWTError):
            read_profile(bad)


class TestKnownConfigs(_Tier2Base):
    def _config_data(self) -> dict[str, Any]:
        return {
            "format": "elowinetool-known-config",
            "version": 1,
            "id": "lutris-ea-app-stable-proton",
            "name": "EA App stable Proton",
            "description": "Pins the shared EA App entries to a stable Proton build.",
            "launcher": "lutris",
            "match": {"names": ["EA App"], "slugs": ["ea-app"], "runners": ["wine"]},
            "settings": {"wine_version": "GE-Proton11-14-x86_64"},
            "notes": ["No local paths or secrets are stored here."],
        }

    def _write_source(self, config: dict[str, Any]) -> Path:
        source = self.root / "known.json"
        source.write_text(json.dumps(config, indent=2), encoding="utf-8")
        return source

    def test_read_rejects_local_paths_and_secrets(self):
        bad = self._config_data()
        bad["notes"] = ["Installed in /home/someone/Games"]
        with self.assertRaisesRegex(EWTError, "local path"):
            read_known_config(self._write_source(bad))
        bad = self._config_data()
        bad["api_key"] = "nope"
        with self.assertRaisesRegex(EWTError, "credential-like"):
            read_known_config(self._write_source(bad))

    def test_shared_ea_app_config_matches_all_need_for_speed_entries(self):
        config = self._config_data()
        config["match"] = {
            "names": [
                "EA App",
                "Need for Speed™ Unbound",
                "Need for Speed Unbound",
                "Need for Speed™ Hot Pursuit Remastered",
                "Need for Speed Hot Pursuit Remastered",
                "Need for Speed™ Most Wanted",
                "Need for Speed Most Wanted",
            ],
            "slugs": [
                "ea-app",
                "need-for-speed-hot-pursuit-remastered",
                "need-for-speed-most-wanted",
            ],
            "runners": ["wine"],
        }
        entries = [
            SimpleNamespace(name="Need for Speed Unbound", slug="ea-app", runner="wine"),
            SimpleNamespace(name="Need for Speed™ Hot Pursuit Remastered", slug="need-for-speed-hot-pursuit-remastered", runner="wine"),
            SimpleNamespace(name="Need for Speed Most Wanted", slug="need-for-speed-most-wanted", runner="wine"),
            SimpleNamespace(name="Some Other Wine Game", slug="other", runner="wine"),
        ]
        resolved = resolve_targets(config, entries)
        self.assertEqual([entry.name for entry in resolved], [
            "Need for Speed Unbound",
            "Need for Speed™ Hot Pursuit Remastered",
            "Need for Speed Most Wanted",
        ])

    def test_import_is_inert_idempotent_and_backed_up(self):
        config = read_known_config(self._write_source(self._config_data()))
        self.assertIn("new local record", describe_import(config, self.store))
        result = import_known_config(config, self.store, self.paths)
        self.assertTrue(result["imported"])
        self.assertIn("lutris-ea-app-stable-proton", self.store.known_configs())
        self.assertNotIn("config_file", json.dumps(self.store.known_configs()))
        backups = list(self.paths.data.glob("**/*ewt-*.bak"))
        self.assertTrue(backups)
        again = import_known_config(config, self.store, self.paths)
        self.assertEqual(again["reason"], "already-imported")

    def test_apply_resolves_local_matches_and_backs_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            config_dir = home / ".local/share/lutris/games"
            config_dir.mkdir(parents=True)
            config_file = config_dir / "ea-app.yml"
            config_file.write_text(
                "runner: wine\n"
                "game_slug: ea-app\n"
                "name: EA App\n"
                "game:\n"
                "  name: EA App\n"
                "  exe: EALauncher.exe\n"
                "wine:\n"
                "  version: GE-Proton11-15-x86_64\n",
                encoding="utf-8",
            )
            config = read_known_config(self._write_source(self._config_data()))
            with patch.dict(os.environ, {"HOME": str(home)}):
                clear_launcher_caches()
                entries = list_lutris_configs()
                self.assertEqual(len(entries), 1)
                self.assertEqual(len(resolve_targets(config, entries)), 1)
                changes = build_changes(config, entries)
                preview = apply_preview(config, changes)
                self.assertIn("-  version: GE-Proton11-15-x86_64", preview)
                self.assertIn("+  version: GE-Proton11-14-x86_64", preview)
                report = apply_known_config(config, changes, confirm=lambda _: True)
                self.assertEqual(report.updated, [config_file])
                self.assertEqual(len(report.backups), 1)
                self.assertIn("GE-Proton11-14-x86_64", config_file.read_text(encoding="utf-8"))
                clear_launcher_caches()
                fresh = list_lutris_configs()
                self.assertTrue(already_satisfied(fresh[0], config))
                self.assertEqual(build_changes(config, fresh), [])

    def _steam_config_data(self) -> dict[str, Any]:
        data = self._config_data()
        data.update({
            "id": "steam-civ-vi-proton-experimental",
            "name": "Sid Meier's Civilization VI on Proton Experimental",
            "description": "Forces Proton Experimental instead of the outdated native Linux binary.",
            "launcher": "steam",
            "match": {
                "appids": ["289070"],
                "names": ["Sid Meier's Civilization VI"],
            },
            "settings": {"compat_tool": "proton_experimental"},
        })
        return data

    def _steam_root(self, include_app: bool = True) -> tuple[Path, Path]:
        label = "with-app" if include_app else "new-app"
        root = self.root / f"steam-{label}"
        (root / "config").mkdir(parents=True)
        (root / "steamapps").mkdir(parents=True)
        (root / "steamapps" / "appmanifest_289070.acf").write_text(
            '"AppState"\n{\n'
            '\t"appid"\t\t"289070"\n'
            "\t\"name\"\t\t\"Sid Meier's Civilization VI\"\n"
            '\t"installdir"\t\t"Civ6"\n'
            '}\n',
            encoding="utf-8",
        )
        config_text = (
            '"InstallConfigStore"\n{\n'
            '\t"Software"\n\t{\n'
            '\t\t"Valve"\n\t\t{\n'
            '\t\t\t"Steam"\n\t\t\t{\n'
            '\t\t\t\t"CompatToolMapping"\n\t\t\t\t{\n'
            '\t\t\t\t\t"0"\n\t\t\t\t\t{\n'
            '\t\t\t\t\t\t"name"\t\t"proton_experimental"\n'
            '\t\t\t\t\t\t"config"\t\t""\n'
            '\t\t\t\t\t\t"priority"\t\t"75"\n'
            '\t\t\t\t\t}\n'
        )
        if include_app:
            config_text += (
                '\t\t\t\t\t"289070"\n\t\t\t\t\t{\n'
                '\t\t\t\t\t\t"name"\t\t""\n'
                '\t\t\t\t\t\t"config"\t\t""\n'
                '\t\t\t\t\t\t"priority"\t\t"0"\n'
                '\t\t\t\t\t}\n'
            )
        config_text += '\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n'
        config = root / "config" / "config.vdf"
        config.write_text(config_text, encoding="utf-8")
        return root, config

    def test_read_accepts_steam_record_and_rejects_wrong_keys(self):
        config = read_known_config(self._write_source(self._steam_config_data()))
        self.assertEqual(config["launcher"], "steam")
        self.assertEqual(config["settings"]["compat_tool"], "proton_experimental")

        bad = self._steam_config_data()
        bad["match"]["slugs"] = ["civ6"]
        with self.assertRaisesRegex(EWTError, "Unsupported steam known config match keys"):
            read_known_config(self._write_source(bad))

        bad = self._steam_config_data()
        bad["settings"] = {"wine_version": "GE-Proton11-14-x86_64"}
        with self.assertRaisesRegex(EWTError, "Unsupported steam known config settings"):
            read_known_config(self._write_source(bad))

        bad = self._steam_config_data()
        bad["settings"]["compat_tool"] = "   "
        with self.assertRaisesRegex(EWTError, "non-empty string"):
            read_known_config(self._write_source(bad))

    def test_steam_apply_pins_existing_and_missing_app_mappings(self):
        config = read_known_config(self._write_source(self._steam_config_data()))
        for include_app in (True, False):
            with self.subTest(include_app=include_app):
                root, config_file = self._steam_root(include_app)
                entries = steam_compat.list_entries([root])
                self.assertEqual(len(entries), 1)
                self.assertEqual(len(resolve_targets(config, entries)), 1)
                changes = build_changes(config, entries)
                preview = apply_preview(config, changes)
                self.assertIn('"proton_experimental"', preview)
                self.assertIn('"250"', preview)
                with patch("elowinetool.known_configs.steam_is_running", return_value=False):
                    report = apply_known_config(config, changes, confirm=lambda _: True)
                self.assertEqual(report.updated, [config_file])
                self.assertEqual(len(report.backups), 1)
                fresh = steam_compat.list_entries([root])[0]
                self.assertEqual(fresh.compat_tool, "proton_experimental")
                self.assertEqual(fresh.priority, steam_compat.FORCED_PRIORITY)
                self.assertTrue(already_satisfied(fresh, config))
                self.assertEqual(build_changes(config, [fresh]), [])

    def test_cli_steam_info_and_dry_run_are_read_only(self):
        config = read_known_config(self._write_source(self._steam_config_data()))
        self.assertTrue(import_known_config(config, self.store, self.paths)["imported"])
        root, config_file = self._steam_root()
        entries = steam_compat.list_entries([root])
        emitted: list[dict[str, Any]] = []
        ctx = SimpleNamespace(
            store=self.store,
            paths=self.paths,
            emit=lambda data, _text: emitted.append(data),
        )
        before = config_file.read_bytes()
        with patch("elowinetool.known_configs.steam_compat.list_entries", return_value=entries):
            cmd_known_configs(SimpleNamespace(action="info", id=config["id"]), ctx)
            cmd_known_configs(
                SimpleNamespace(action="apply", id=config["id"], dry_run=True, yes=False), ctx
            )
        self.assertEqual(config_file.read_bytes(), before)
        self.assertEqual(emitted[0]["matches"][0]["appid"], "289070")
        self.assertIn('"proton_experimental"', emitted[1]["preview"])

    def test_cli_info_and_dry_run_are_read_only(self):
        config = read_known_config(self._write_source(self._config_data()))
        self.assertTrue(import_known_config(config, self.store, self.paths)["imported"])
        emitted: list[dict[str, Any]] = []
        ctx = SimpleNamespace(
            store=self.store,
            paths=self.paths,
            emit=lambda data, _text: emitted.append(data),
        )
        config_id = config["id"]
        before = {
            item: item.stat().st_mtime_ns
            for item in self.paths.data.rglob("*") if item.is_file()
        }
        with patch("elowinetool.known_configs.lutris_config.list_configs", return_value=[]):
            cmd_known_configs(SimpleNamespace(action="info", id=config_id), ctx)
            cmd_known_configs(
                SimpleNamespace(action="apply", id=config_id, dry_run=True, yes=False), ctx
            )
        after = {
            item: item.stat().st_mtime_ns
            for item in self.paths.data.rglob("*") if item.is_file()
        }
        self.assertEqual(before, after)
        self.assertEqual(emitted[0]["config"]["id"], config_id)
        self.assertIn("No configuration changes", emitted[1]["preview"])

    def test_import_and_remove_without_a_state_file(self):
        config = read_known_config(self._write_source(self._config_data()))
        self.paths.state_file.unlink()
        result = import_known_config(config, self.store, self.paths)
        self.assertTrue(result["imported"])
        self.assertIsNone(result["backup"])
        self.assertTrue(self.paths.state_file.is_file())

        self.paths.state_file.unlink()
        ctx = SimpleNamespace(
            store=self.store,
            paths=self.paths,
            emit=lambda _data, _text: None,
        )
        with patch("elowinetool.cli.confirm_changes", return_value=True):
            cmd_known_configs(
                SimpleNamespace(
                    action="remove", id=result["id"], dry_run=False, yes=False,
                ),
                ctx,
            )
        self.assertIsNone(self.store.get_known_config(result["id"]))

    def test_screening_covers_common_secret_and_path_variants(self):
        for field in ("token", "auth", "session", "cookie", "pwd", "passphrase"):
            with self.subTest(field=field):
                bad = self._config_data()
                bad[field] = "nope"
                with self.assertRaisesRegex(EWTError, "credential-like"):
                    read_known_config(self._write_source(bad))
        for value in (
            "~/Games/Demo", "~alice/.wine", "C:/Games/Demo", r"C:\Games\Demo",
            r"\\server\share\game", "/usr/bin/wine",
        ):
            with self.subTest(value=value):
                bad = self._config_data()
                bad["notes"] = [f"Installed in {value}"]
                with self.assertRaisesRegex(EWTError, "local path"):
                    read_known_config(self._write_source(bad))
        bad = self._config_data()
        bad["extra"] = "ignored"
        with self.assertRaisesRegex(EWTError, "Unknown known config fields"):
            read_known_config(self._write_source(bad))

    def test_steam_apply_refuses_while_steam_is_running(self):
        config = read_known_config(self._write_source(self._steam_config_data()))
        root, config_file = self._steam_root()
        changes = build_changes(config, steam_compat.list_entries([root]))
        before = config_file.read_bytes()
        with patch("elowinetool.known_configs.steam_is_running", return_value=True):
            with self.assertRaisesRegex(EWTError, "Steam is running"):
                apply_known_config(config, changes, confirm=lambda _: True)
        self.assertEqual(config_file.read_bytes(), before)

    def test_cli_steam_apply_refuses_while_steam_is_running(self):
        config = read_known_config(self._write_source(self._steam_config_data()))
        self.assertTrue(import_known_config(config, self.store, self.paths)["imported"])
        root, config_file = self._steam_root()
        entries = steam_compat.list_entries([root])
        before = config_file.read_bytes()
        ctx = SimpleNamespace(
            store=self.store,
            paths=self.paths,
            emit=lambda _data, _text: None,
        )
        with patch("elowinetool.known_configs.steam_compat.list_entries", return_value=entries), \
             patch("elowinetool.cli.steam_is_running", return_value=True):
            with self.assertRaisesRegex(EWTError, "Steam is running"):
                cmd_known_configs(
                    SimpleNamespace(
                        action="apply", id=config["id"], dry_run=False, yes=True,
                    ),
                    ctx,
                )
        self.assertEqual(config_file.read_bytes(), before)

    def test_multiple_steam_matches_share_one_file_change(self):
        root = self.root / "steam-multi"
        (root / "config").mkdir(parents=True)
        (root / "steamapps").mkdir(parents=True)
        for appid in ("221640", "221641"):
            (root / "steamapps" / f"appmanifest_{appid}.acf").write_text(
                f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n'
                f'\t"name"\t\t"Game {appid}"\n}}\n',
                encoding="utf-8",
            )
        config_file = root / "config" / "config.vdf"
        config_file.write_text(
            '"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n'
            '\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"CompatToolMapping"\n\t\t\t\t{\n'
            '\t\t\t\t\t"0"\n\t\t\t\t\t{\n\t\t\t\t\t\t"name"\t\t"proton_experimental"\n'
            '\t\t\t\t\t\t"config"\t\t""\n\t\t\t\t\t\t"priority"\t\t"75"\n'
            '\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
            encoding="utf-8",
        )
        data = self._config_data()
        data.update({
            "id": "steam-multi-test",
            "name": "Steam multi test",
            "launcher": "steam",
            "match": {"appids": ["221640", "221641"]},
            "settings": {"compat_tool": "proton_experimental"},
        })
        config = read_known_config(self._write_source(data))
        entries = steam_compat.list_entries([root])
        self.assertEqual(len(entries), 2)
        changes = build_changes(config, entries)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0].path, config_file)
        with patch("elowinetool.known_configs.steam_is_running", return_value=False):
            report = apply_known_config(config, changes, confirm=lambda _: True)
        self.assertEqual(report.updated, [config_file])
        self.assertEqual(len(report.backups), 1)
        for fresh in steam_compat.list_entries([root]):
            self.assertTrue(already_satisfied(fresh, config))
        self.assertEqual(build_changes(config, steam_compat.list_entries([root])), [])

    def test_steam_vdf_handles_casing_crlf_and_inline_blocks(self):
        crlf = (
            '"InstallConfigStore"\r\n{\r\n'
            '\t"compattoolmapping"\r\n\t{\r\n'
            '\t\t"289070"\r\n\t\t{\r\n'
            '\t\t\t"Name"\t\t"old"\r\n'
            '\t\t\t"Config"\t\t"beta"\r\n'
            '\t\t\t"Priority"\t\t"75"\r\n'
            '\t\t}\r\n\t}\r\n}\r\n'
        )
        updated = steam_compat.render_change(crlf, "289070", "proton_experimental")
        self.assertEqual(updated.count("\r\n"), crlf.count("\r\n"))
        self.assertNotIn('"Name"', updated)
        self.assertNotIn('"Priority"', updated)
        self.assertIn('"name"\t\t"proton_experimental"', updated)
        self.assertIn('"priority"\t\t"250"', updated)
        self.assertEqual(updated.count('"name"'), 1)
        self.assertEqual(updated.count('"priority"'), 1)

        inline = (
            '"InstallConfigStore"\n{\n'
            '"CompatToolMapping" { "289070" { "Name" "old" "Config" "beta" "Priority" "75" } }\n'
            "}\n"
        )
        updated = steam_compat.render_change(inline, "289070", "proton_experimental")
        self.assertIn(
            '"289070" { "name" "proton_experimental" "config" "" "priority" "250" }',
            updated,
        )
        inline_missing = (
            '"InstallConfigStore"\n{\n'
            '"CompatToolMapping" { "0" { "name" "proton_experimental" "config" "" "priority" "75" } }\n'
            "}\n"
        )
        updated = steam_compat.render_change(
            inline_missing, "289070", "proton_experimental"
        )
        self.assertIn('"289070" { "name" "proton_experimental"', updated)

    def test_steam_vdf_rejects_invalid_utf8(self):
        bad = self.root / "bad-config.vdf"
        bad.write_bytes(b'"InstallConfigStore"\n{\n\xff\n}\n')
        entry = steam_compat.SteamCompatEntry(
            appid="289070", name="Broken", path=bad,
            compat_tool="", config="", priority="",
        )
        with self.assertRaisesRegex(EWTError, "not valid UTF-8"):
            steam_compat.propose_changes([entry], "proton_experimental")

    def test_stale_steam_mappings_are_not_treated_as_installed(self):
        root = self.root / "steam-stale"
        (root / "config").mkdir(parents=True)
        (root / "steamapps").mkdir(parents=True)
        (root / "steamapps" / "appmanifest_289070.acf").write_text(
            '"AppState"\n{\n\t"appid"\t\t"289070"\n'
            '\t"name"\t\t"Civ VI"\n}\n',
            encoding="utf-8",
        )
        (root / "config" / "config.vdf").write_text(
            '"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n'
            '\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"CompatToolMapping"\n\t\t\t\t{\n'
            '\t\t\t\t\t"999999"\n\t\t\t\t\t{\n\t\t\t\t\t\t"name"\t\t"proton_experimental"\n'
            '\t\t\t\t\t\t"config"\t\t""\n\t\t\t\t\t\t"priority"\t\t"250"\n'
            '\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n',
            encoding="utf-8",
        )
        self.assertEqual(
            [entry.appid for entry in steam_compat.list_entries([root])],
            ["289070"],
        )
        self.assertEqual(
            sorted(
                entry.appid
                for entry in steam_compat.list_entries([root], installed_only=False)
            ),
            ["289070", "999999"],
        )

    def test_lutris_env_merge_and_runner_options_alignment(self):
        home = self.root / "home"
        config_dir = home / ".local/share/lutris/games"
        config_dir.mkdir(parents=True)
        config_file = config_dir / "demo.yml"
        config_file.write_text(
            "runner: wine\n"
            "game_slug: demo\n"
            "name: Demo\n"
            "wine:\n"
            "  version: GE-Proton11-15-x86_64\n"
            "runner_options:\n"
            "  version: GE-Proton11-15-x86_64\n"
            "  env:\n"
            "    FOO: bar\n"
            "    DXVK_HUD: ' 1 '\n",
            encoding="utf-8",
        )
        data = self._config_data()
        data.update({
            "id": "lutris-env-merge-test",
            "name": "Lutris env merge test",
            "match": {"names": ["Demo"]},
            "settings": {
                "wine_version": "GE-Proton11-14-x86_64",
                "env": {"DXVK_HUD": "1"},
            },
        })
        config = read_known_config(self._write_source(data))
        with patch.dict(os.environ, {"HOME": str(home)}):
            clear_launcher_caches()
            entries = list_lutris_configs()
            changes = build_changes(config, entries)
            self.assertEqual(len(changes), 1)
            report = apply_known_config(config, changes, confirm=lambda _: True)
            self.assertEqual(report.updated, [config_file])
            text = config_file.read_text(encoding="utf-8")
            self.assertIn("FOO: bar", text)
            self.assertIn("DXVK_HUD: '1'", text)
            clear_launcher_caches()
            fresh = list_lutris_configs()
            self.assertEqual(describe_lutris_config(fresh[0])["wine_version"],
                             "GE-Proton11-14-x86_64")
            self.assertTrue(already_satisfied(fresh[0], config))
            self.assertEqual(build_changes(config, fresh), [])


class TestConfirmationRefusals(unittest.TestCase):
    """A negative answer at a CLI prompt must never fall through to a write."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(Paths(self.root / "config", self.root / "data"))
        self.emitted: list[Any] = []
        exe = self.root / "Game.exe"
        exe.write_bytes(b"exe")
        self.game = make_game(
            "Game", runner_id="proton-test", exe=str(exe), steam_appid="221640",
        )
        self.game_id = self.store.add_game(self.game)
        self.ctx = SimpleNamespace(
            store=self.store,
            paths=Paths(self.root / "config", self.root / "data"),
            settings=Settings(Paths(self.root / "config", self.root / "data")),
            tools={
                "protontricks": "/usr/bin/protontricks",
                "protontricks-launch": "/usr/bin/protontricks-launch",
            },
            runner=Mock(return_value=object()),
            as_json=False,
            emit=lambda data, _text: self.emitted.append(data),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_steam_launch_options_refusal(self):
        change = FileChange(
            self.root / "config.vdf", "before\n", "after\n", label="Steam"
        )
        with patch("elowinetool.cli.confirm_changes", return_value=False), \
             patch("elowinetool.cli.steam_is_running", return_value=False), \
             patch("elowinetool.cli.steam_launch_options", return_value={}), \
             patch("elowinetool.cli.propose_steam_changes", return_value=[change]), \
             patch("elowinetool.cli.apply_steam_options") as writer:
            cmd_games(
                SimpleNamespace(
                    action="steam-launch-options", id=self.game_id,
                    options="--test", dry_run=False, yes=False,
                ),
                self.ctx,
            )
        writer.assert_not_called()

    def test_protontricks_actions_refusal(self):
        with patch("elowinetool.cli.confirm_changes", return_value=False), \
             patch("elowinetool.cli.apply_protontricks_verbs") as verbs, \
             patch("elowinetool.cli.launch") as launch:
            cmd_protontricks(
                SimpleNamespace(
                    action="verbs", id=self.game_id, verbs=["d3dx9"],
                    set_id=None, dry_run=False, yes=False,
                ),
                self.ctx,
            )
            cmd_protontricks(
                SimpleNamespace(
                    action="launch", id=self.game_id, exe=self.game["exe"],
                    game_args="", runner="proton-test", dry_run=False,
                    no_wait=False, yes=False,
                ),
                self.ctx,
            )
        verbs.assert_not_called()
        launch.assert_not_called()
        self.ctx.runner.assert_not_called()

    def test_lutris_edit_refusal(self):
        entry = SimpleNamespace(
            name="Demo", slug="demo", key="demo", runner="wine",
            path=self.root / "demo.yml",
            config={"game": {"name": "Demo"}, "wine": {"version": "old"}},
        )
        change = FileChange(entry.path, "before\n", "after\n", label="Lutris")
        with patch("elowinetool.cli.confirm_changes", return_value=False), \
             patch("elowinetool.cli.find_lutris_config", return_value=entry), \
             patch("elowinetool.cli.propose_lutris_change", return_value=change), \
             patch("elowinetool.cli.apply_lutris_config") as writer:
            cmd_lutris(
                SimpleNamespace(
                    action="edit", id="demo", values=["dxvk=false"],
                    dry_run=False, yes=False,
                ),
                self.ctx,
            )
        writer.assert_not_called()


class TestDependencySuggestions(_Tier2Base):
    def test_game_metadata_suggests_verbs(self):
        game = make_game(
            "Demo DX9", notes="Needs DirectX 9 and Visual C++ runtime",
        )
        game_id = self.store.add_game(game)
        report = suggest(self.store, self.paths, game_id=game_id)
        targets = {item["target"] for item in report["suggestions"]}
        self.assertIn("d3dx9", targets)
        self.assertIn("vcrun2022", targets)
        self.assertIn("Advisory only", describe_suggestions(report))

    def test_missing_dll_is_only_a_hint(self):
        report = suggest(self.store, self.paths, prefix_id="main")
        targets = {item["target"] for item in report["suggestions"]}
        self.assertIn("d3dx9", targets)
        self.assertIn("vcrun2022", targets)
        self.assertEqual(report["prefix_id"], "main")

    def test_suggestions_are_read_only(self):
        before = self.store.save
        state = str(self.store.data)
        suggest(self.store, self.paths, prefix_id="main")
        self.assertEqual(str(self.store.data), state)
        self.assertEqual(self.store.save, before)


class TestTier2Cli(_Tier2Base):
    def test_parser_accepts_all_tier2_commands(self):
        parser = build_parser()
        cases = [
            (["programs", "scan", "p"], "programs", "scan"),
            (["programs", "add", "p", "demo", "--dry-run"], "programs", "add"),
            (["drives", "list", "p"], "drives", "list"),
            (["drives", "add", "p", "D", "/tmp", "--dry-run"], "drives", "add"),
            (["backup", "export", "p", "/tmp/b.tar.gz", "--files", "--dry-run"], "backup", "export"),
            (["backup", "restore", "/tmp/b.tar.gz", "--dry-run"], "backup", "restore"),
            (["profiles", "list"], "profiles", "list"),
            (["profiles", "save", "Fast", "--mangohud", "--sync-mode", "fsync"], "profiles", "save"),
            (["profiles", "apply", "fast", "--game", "g", "--yes"], "profiles", "apply"),
            (["profiles", "export", "/tmp/p.json", "--dry-run"], "profiles", "export"),
            (["profiles", "import", "/tmp/p.json", "--dry-run"], "profiles", "import"),
            (["fixes", "suggest", "--prefix", "p"], "fixes", "suggest"),
        ]
        for argv, command, action in cases:
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                self.assertEqual(args.command, command)
                self.assertEqual(args.action, action)

    def test_cli_drives_add_dry_run_writes_nothing(self):
        target = self.root / "games"
        target.mkdir()
        emitted: list[Any] = []
        ctx = SimpleNamespace(store=self.store, emit=lambda data, _text: emitted.append(data))
        cmd_drives(
            SimpleNamespace(
                action="add", id="main", letter="D", target=str(target),
                dry_run=True,
            ),
            ctx,
        )
        self.assertFalse((self.prefix_dir / "dosdevices" / "d:").exists())
        self.assertEqual(emitted[-1]["letter"], "D")

    def test_cli_backup_export_dry_run_writes_nothing(self):
        out = self.root / "out"
        out.mkdir()
        emitted: list[Any] = []
        ctx = SimpleNamespace(store=self.store, emit=lambda data, _text: emitted.append(data))
        cmd_backup(
            SimpleNamespace(
                action="export", id="main", target=str(out / "b.tar.gz"),
                files=False, dry_run=True,
            ),
            ctx,
        )
        self.assertFalse((out / "b.tar.gz").exists())

    def test_cli_programs_scan_is_read_only(self):
        emitted: list[Any] = []
        ctx = SimpleNamespace(store=self.store, emit=lambda data, _text: emitted.append(data))
        cmd_programs(SimpleNamespace(action="scan", id="main"), ctx)
        self.assertEqual(emitted[-1], [])

    def test_cli_profiles_list(self):
        save_performance_profile(self.settings, "Fast", {"sync_mode": "fsync"})
        self.settings.save()
        emitted: list[Any] = []
        ctx = SimpleNamespace(
            store=self.store, settings=self.settings, ctx=None,
            emit=lambda data, _text: emitted.append(data),
        )
        cmd_profiles(SimpleNamespace(action="list"), ctx)
        self.assertIn("fast", emitted[-1])


class TestNewCliCommands(unittest.TestCase):
    def test_parser_accepts_template_and_exe_commands(self):
        parser = build_parser()
        args = parser.parse_args(["templates", "save", "Profile", "--from", "p", "--set", "deps"])
        self.assertEqual(args.command, "templates")
        self.assertEqual(args.action, "save")
        self.assertEqual(args.from_id, "p")
        self.assertEqual(args.set_id, "deps")
        args = parser.parse_args(["templates", "apply", "p", "t1", "--dry-run"])
        self.assertTrue(args.dry_run)
        args = parser.parse_args(["templates", "clone", "p", "Copy"])
        self.assertEqual(args.name, "Copy")
        args = parser.parse_args(["prefixes", "run", "p", "/tmp/game.exe", "--args=--windowed"])
        self.assertEqual(args.action, "run")
        self.assertEqual(args.exe, "/tmp/game.exe")
        args = parser.parse_args(["prefixes", "shortcut", "p", "/tmp/game.exe", "--name", "Demo"])
        self.assertEqual(args.action, "shortcut")
        self.assertEqual(args.name, "Demo")
        args = parser.parse_args(["prefixes", "health", "p"])
        self.assertEqual(args.action, "health")
        self.assertEqual(args.id, "p")

    def test_parser_accepts_config_commands(self):
        parser = build_parser()
        args = parser.parse_args(["--json", "prefixes", "config", "p", "dxvk=true"])
        self.assertEqual(args.action, "config")
        self.assertEqual(args.values, ["dxvk=true"])
        args = parser.parse_args(["verbs", "apply", "p", "d3dx9", "--dry-run"])
        self.assertEqual(args.verbs, ["d3dx9"])
        self.assertTrue(args.dry_run)
        args = parser.parse_args(["lutris", "edit", "game", "dxvk=false", "--yes"])
        self.assertTrue(args.yes)
        args = parser.parse_args(["launchers", "config", "--launcher", "lutris"])
        self.assertEqual(args.launchers, ["lutris"])
        args = parser.parse_args(["steam-dependencies"])
        self.assertEqual(args.command, "steam-dependencies")

    def test_parser_accepts_cli_gui_parity_options(self):
        parser = build_parser()
        args = parser.parse_args(["runners", "list", "--recommended-only"])
        self.assertTrue(args.recommended_only)
        args = parser.parse_args(["launchers", "launch", "lutris", "--dry-run"])
        self.assertEqual(args.command, "launchers")
        self.assertEqual(args.action, "launch")
        self.assertEqual(args.id, "lutris")
        self.assertTrue(args.dry_run)

    def test_launchers_launch_dry_run_does_not_start_process(self):
        launcher = SimpleNamespace(
            id="lutris", name="Lutris", metadata_only=False,
            command_text="lutris", to_dict=lambda: {"id": "lutris"},
        )
        emitted: list[Any] = []
        ctx = SimpleNamespace(
            tools={}, emit=lambda data, text: emitted.append((data, text)),
        )
        with patch("elowinetool.cli.detect_launchers", return_value=[launcher]), \
                patch("elowinetool.cli.launch_launcher") as starter:
            cmd_launchers(
                SimpleNamespace(action="launch", id="lutris", dry_run=True), ctx,
            )
        starter.assert_called_once_with(launcher, dry_run=True)
        self.assertTrue(emitted[-1][0]["dry_run"])

    def test_parser_accepts_protontricks_commands(self):
        parser = build_parser()
        args = parser.parse_args(["protontricks", "verbs", "game", "d3dx9", "--dry-run"])
        self.assertEqual(args.command, "protontricks")
        self.assertEqual(args.action, "verbs")
        self.assertEqual(args.verbs, ["d3dx9"])
        self.assertTrue(args.dry_run)
        args = parser.parse_args([
            "protontricks", "launch", "game", "--exe", "/tmp/game.exe",
            "--args=--windowed", "--dry-run",
        ])
        self.assertEqual(args.action, "launch")
        self.assertEqual(args.exe, "/tmp/game.exe")
        self.assertEqual(args.game_args, "--windowed")
        args = parser.parse_args([
            "games", "add", "Game", "--exe", "/tmp/game.exe", "--protontricks",
        ])
        self.assertTrue(args.protontricks)

    def test_cli_protontricks_dry_run_previews_without_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "Game.exe"
            exe.write_bytes(b"exe")
            store = Store(Paths(root / "config", root / "data"))
            store.add_game(make_game(
                "Game", runner_id="proton-test", exe=str(exe), steam_appid="221640",
            ))
            emitted: list[Any] = []
            ctx = SimpleNamespace(
                store=store,
                tools={
                    "protontricks": "/usr/bin/protontricks",
                    "protontricks-launch": "/usr/bin/protontricks-launch",
                },
                emit=lambda data, _text: emitted.append(data),
            )
            cmd_protontricks(
                SimpleNamespace(
                    action="verbs", id="game", verbs=["d3dx9", "vcrun2022"],
                    set_id=None, dry_run=True, yes=False,
                ),
                ctx,
            )
            self.assertIn("/usr/bin/protontricks 221640 d3dx9 vcrun2022", emitted[-1]["command"])
            cmd_protontricks(
                SimpleNamespace(
                    action="launch", id="game", exe=None, game_args=None,
                    runner=None, no_wait=False, dry_run=True, yes=False,
                ),
                ctx,
            )
            self.assertNotIn("pid", emitted[-1])

    def test_cli_prefix_config_edit_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = Store(Paths(root / "config", root / "data"))
            prefix_id = store.add_prefix({
                "name": "Test", "path": str(root / "prefix"), "arch": "win64",
            })
            emitted: list[Any] = []
            ctx = SimpleNamespace(store=store, emit=lambda data, _text: emitted.append(data))
            cmd_prefixes(
                SimpleNamespace(
                    action="config", id=prefix_id,
                    values=["windows_version=win10", "dxvk=true"],
                ),
                ctx,
            )
            config = store.get_prefix(prefix_id)["config"]
            self.assertEqual(config["windows_version"], "win10")
            self.assertIs(config["dxvk"], True)
            cmd_prefixes(
                SimpleNamespace(action="config", id=prefix_id, values=[]), ctx,
            )
            self.assertEqual(emitted[-1]["windows_version"], "win10")


class TestReleasePackaging(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent

    def test_desktop_file_is_generic(self):
        text = (self.ROOT / "share/applications/elowinetool.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=ewt gui", text)
        self.assertIn("Icon=elowinetool", text)

    def test_project_metadata_is_complete(self):
        text = (self.ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for expected in ('license = {file = "LICENSE"}', "authors = [", "classifiers = ["):
            self.assertIn(expected, text)
        self.assertIn(f'version = "{__version__}"', text)

    def test_makefile_installs_a_normal_package(self):
        text = (self.ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertIn("pipx install --system-site-packages --force", text)
        self.assertNotIn("--editable", text)
        self.assertIn("XDG_DATA_HOME", text)
        self.assertIn("gtk-update-icon-cache", text)

    def test_installed_desktop_entry_uses_absolute_command(self):
        if not shutil.which("make"):
            self.skipTest("make is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            data_dir = root / "share"
            subprocess.run(
                [
                    "make", "desktop",
                    f"PIPX_BIN_DIR={bin_dir}",
                    f"XDG_DATA_HOME={data_dir}",
                    f"PYTHON={sys.executable}",
                ],
                cwd=self.ROOT,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            entry = (data_dir / "applications/elowinetool.desktop").read_text(encoding="utf-8")
            self.assertIn(f"Exec={bin_dir}/ewt gui", entry)
            self.assertIn(f"TryExec={bin_dir}/ewt", entry)
            self.assertNotIn("Exec=ewt gui", entry)

    def test_docs_have_no_private_paths_or_placeholder_remote(self):
        for relative in ("README.md", "DEVELOPMENT.md", "AGENTS.md"):
            text = (self.ROOT / relative).read_text(encoding="utf-8")
            self.assertNotIn(str(Path.home()), text, relative)
            self.assertNotRegex(
                text, r"(?<![\w/])/(?:home|Users)/[A-Za-z0-9._-]+/", msg=relative,
            )
            self.assertNotRegex(
                text, r"/mnt/[A-Za-z0-9._-]+/[Ff]ixes", msg=relative,
            )
            self.assertNotIn("github.com/<", text, relative)
            for marker in ("ghp_", "github_pat_", "AIza", "AKIA", "-----BEGIN"):
                self.assertNotIn(marker, text, relative)


class TestUpdater(unittest.TestCase):
    @staticmethod
    def _archive(version: str = "9.8.7") -> bytes:
        files = {
            "EloWineTool-main/pyproject.toml": (
                '[project]\nname = "elowinetool"\nversion = "' + version + '"\n'
            ),
            "EloWineTool-main/src/elowinetool/__init__.py": (
                '__version__ = "' + version + '"\n'
            ),
            "EloWineTool-main/share/applications/elowinetool.desktop": (
                "[Desktop Entry]\nExec=ewt gui\nTryExec=ewt\n"
            ),
            "EloWineTool-main/share/icons/hicolor/scalable/apps/elowinetool.svg": "<svg/>",
        }
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, content in files.items():
                payload = content.encode("utf-8")
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
        return buffer.getvalue()

    @staticmethod
    def _release_payload(version: str = "9.8.7") -> bytes:
        tag = f"v{version}"
        return json.dumps({
            "tag_name": tag,
            "html_url": (
                "https://github.com/QuantumWarpCode/EloWineTool/releases/tag/" + tag
            ),
            "tarball_url": (
                "https://api.github.com/repos/QuantumWarpCode/EloWineTool/tarball/refs/tags/"
                + tag
            ),
        }).encode("utf-8")

    def test_fetch_release_uses_latest_release_api(self):
        with patch(
            "elowinetool.updater._fetch",
            return_value=self._release_payload(),
        ) as fetch:
            release = fetch_release()
        self.assertEqual(release.version, "9.8.7")
        self.assertEqual(release.tag, "v9.8.7")
        self.assertIn("/releases/latest", fetch.call_args.args[0])
        self.assertEqual(fetch.call_args.kwargs["accept"], "application/vnd.github+json")

    def test_fetch_remote_version_uses_release_tag(self):
        with patch(
            "elowinetool.updater._fetch",
            return_value=self._release_payload(),
        ) as fetch:
            self.assertEqual(fetch_remote_version(), "9.8.7")
        self.assertNotIn("raw.githubusercontent.com", fetch.call_args.args[0])

    def test_download_update_uses_release_tarball(self):
        archive = self._archive()
        with patch(
            "elowinetool.updater._fetch",
            side_effect=[self._release_payload(), archive],
        ) as fetch:
            package = download_update()
        self.assertEqual(package.version, "9.8.7")
        self.assertEqual(package.archive, archive)
        self.assertIn("/releases/tag/v9.8.7", package.url)
        self.assertIn("/tarball/refs/tags/v9.8.7", fetch.call_args_list[1].args[0])

    def test_release_tag_must_be_a_version(self):
        payload = json.dumps({
            "tag_name": "main",
            "html_url": "https://github.com/QuantumWarpCode/EloWineTool/releases/tag/main",
            "tarball_url": (
                "https://api.github.com/repos/QuantumWarpCode/EloWineTool/tarball/refs/tags/main"
            ),
        }).encode("utf-8")
        with patch("elowinetool.updater._fetch", return_value=payload):
            with self.assertRaises(EWTError):
                fetch_release()

    def test_archive_rejects_path_traversal(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            payload = b"bad"
            info = tarfile.TarInfo("../evil.txt")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(EWTError):
                _extract_project(buffer.getvalue(), Path(tmp) / "source")

    def test_install_update_reinstalls_and_refreshes_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            paths.ensure()
            package = UpdatePackage(version="9.8.7", archive=self._archive())
            commands: list[list[str]] = []

            def fake_run(command: list[str]) -> str:
                commands.append(command)
                if command[1:4] == ["environment", "--value", "PIPX_BIN_DIR"]:
                    return str(root / "bin")
                return ""

            def fake_which(name: str) -> str | None:
                return "/usr/bin/pipx" if name == "pipx" else None

            logs: list[str] = []
            with patch("elowinetool.updater.shutil.which", side_effect=fake_which), patch(
                "elowinetool.updater._run_command", side_effect=fake_run
            ):
                result = install_update(package, paths, logs.append)

            self.assertEqual(result.previous_version, __version__)
            self.assertEqual(result.installed_version, "9.8.7")
            self.assertTrue(any(command[:2] == ["/usr/bin/pipx", "install"] for command in commands))
            entry = (root / "applications/elowinetool.desktop").read_text(encoding="utf-8")
            self.assertIn(f"Exec={root}/bin/ewt gui", entry)
            self.assertIn(f"TryExec={root}/bin/ewt", entry)
            self.assertTrue((root / "icons/hicolor/scalable/apps/elowinetool.svg").is_file())
            self.assertIn("Installing EloWineTool 9.8.7 with pipx", logs)


class TestInstallerMetadata(unittest.TestCase):
    """Installer scripts are inspected as metadata and never executed."""

    LUTRIS_TEXT = """name: Test Game
game_slug: test-game
version: Installer
slug: test-game-installer
runner: wine
script:
  game:
    exe: $GAMEDIR/drive_c/game/Game.exe
    prefix: $GAMEDIR
  files:
  - installer: "N/A:Select the setup file"
  - https://example.invalid/setup.exe
  installer:
  - task:
      name: wineexec
  - write_file:
      path: note.txt
  require-binaries: wine
"""

    POL_TEXT = """#!/usr/bin/env playonlinux-bash
# Date: 2020-01-01
# Author: Script Author
PREFIX="TestPrefix"
TITLE="Test Game"
WINEVERSION="9.0"
EDITOR="Publisher"
GAME_URL="example.com"
AUTHOR="Script Author"
POL_SetupWindow_SetID 3251
POL_SetupWindow_presentation "$TITLE" "$EDITOR" "$GAME_URL" "$AUTHOR" "$PREFIX"
POL_Download "https://example.invalid/payload.exe"
POL_Wine start /unix setup.exe
"""

    def test_lutris_installer_metadata_is_parsed(self):
        view = parse_lutris_installer_text(self.LUTRIS_TEXT)
        self.assertTrue(view.wrapped)
        self.assertEqual(view.name, "Test Game")
        self.assertEqual(view.game_slug, "test-game")
        self.assertEqual(view.runner, "wine")
        self.assertIn("exe", view.game_fields)
        self.assertIn("prefix", view.game_fields)
        self.assertEqual(view.installer_step_counts, {"task": 1, "write_file": 1})
        self.assertEqual(view.requirements["require-binaries"], "wine")
        kinds = [item["kind"] for item in view.file_summary]
        self.assertIn("user-provided", kinds)
        self.assertIn("url", kinds)

    def test_malformed_lutris_yaml_is_reported_as_a_warning(self):
        view = parse_lutris_installer_text("name: [unclosed")
        self.assertTrue(view.warnings)
        self.assertEqual(view.name, "")

    def test_pol_script_is_parsed_lexically_with_risk_flags(self):
        view = parse_pol_script_text(self.POL_TEXT)
        self.assertEqual(view.title, "Test Game")
        self.assertEqual(view.prefix, "TestPrefix")
        self.assertEqual(view.wine_version, "9.0")
        self.assertEqual(view.publisher, "Publisher")
        self.assertEqual(view.script_id, "3251")
        self.assertEqual(view.header["Author"], "Script Author")
        self.assertIn("download command", view.risk_flags)
        self.assertIn("wine execution", view.risk_flags)

    def test_inspection_and_import_do_not_execute_or_modify_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "test-game.yml"
            script.write_text(self.LUTRIS_TEXT, encoding="utf-8")
            before = (script.read_bytes(), script.stat().st_mtime_ns)

            with patch("subprocess.Popen") as popen, patch(
                "urllib.request.urlopen"
            ) as urlopen:
                view = inspect_script(script)
                record = game_record_from_view(view)
                summary = summarize_install_scripts([view])

            popen.assert_not_called()
            urlopen.assert_not_called()
            self.assertEqual((script.read_bytes(), script.stat().st_mtime_ns), before)
            self.assertTrue(record["metadata_only"])
            self.assertFalse(record.get("exe"))
            self.assertIn("Metadata-only", record["notes"])
            self.assertTrue(summary["read_only"])

    def test_cli_import_previews_then_saves_inert_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            store = Store(paths)
            script = root / "test-game.yml"
            script.write_text(self.LUTRIS_TEXT, encoding="utf-8")
            emitted: list[Any] = []
            ctx = SimpleNamespace(store=store, emit=lambda data, _: emitted.append(data))
            args = SimpleNamespace(
                action="import", paths=[str(script)], kind="auto",
                dry_run=False, yes=False,
            )
            cmd_scripts(args, ctx)
            self.assertEqual(store.games(), {})
            self.assertEqual(emitted[-1]["would_import"], 1)

            args.yes = True
            cmd_scripts(args, ctx)
            self.assertEqual(len(store.games()), 1)
            game = next(iter(store.games().values()))
            self.assertTrue(game["metadata_only"])
            self.assertEqual(game["source"], "lutris-installer")


class TestRunnerAvailability(unittest.TestCase):
    """Upstream availability checks are read-only and degrade gracefully."""

    GE_SOURCE = RELEASE_SOURCES[1]

    def test_curated_sources_are_metadata_only(self):
        validate_sources()
        for source in RELEASE_SOURCES:
            with self.subTest(source=source.key):
                self.assertTrue(source.url.startswith("https://"))
                self.assertIn(source.parser, {"github_tags", "winehq_rss"})
                self.assertNotIn("/releases/download/", source.url)

    def test_pure_release_parsers(self):
        tags = json.dumps([
            {"name": "GE-Proton11-14", "html_url": "https://github.example/tag/11-14"},
            {"name": "GE-Proton11-14-rc1", "html_url": "https://github.example/tag/rc"},
            {"name": "unrelated"},
        ]).encode()
        releases = parse_github_tags(tags, self.GE_SOURCE)
        self.assertEqual([item.version for item in releases], ["11-14"])
        self.assertTrue(
            releases[0].release_url.startswith(
                "https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/"
            )
        )

        rss = b"""<?xml version="1.0"?>
        <rss><channel>
          <item><title>Wine 11.0 Released</title><link>https://www.winehq.org/announce/11.0</link></item>
          <item><title>Vkd3d 2.2 Released</title><link>https://www.winehq.org/announce/vkd3d</link></item>
        </channel></rss>"""
        releases = parse_winehq_rss(rss, RELEASE_SOURCES[0])
        self.assertEqual([item.version for item in releases], ["11.0"])

    def test_fetch_reports_offline_sources_without_raising(self):
        def opener(url: str, timeout: float) -> bytes:
            if "proton-ge-custom" in url:
                return json.dumps([
                    {"name": "GE-Proton11-14", "html_url": "https://github.example/tag"}
                ]).encode()
            raise OSError("offline")

        report = fetch_releases(RELEASE_SOURCES[:2], opener=opener, timeout=1)
        self.assertEqual([source.ok for source in report.sources], [False, True])
        self.assertEqual(len(report.releases), 1)

    def test_compare_installed_detects_updates_and_preserves_variants(self):
        report = AvailabilityReport(
            checked_at="2026-11-28T00:00:00+00:00",
            sources=(
                SourceStatus("proton-ge", "GE-Proton", True),
                SourceStatus("wine", "Wine", True),
            ),
            releases=(
                ReleaseInfo(
                    source=self.GE_SOURCE.source_id, runner_type="proton-ge",
                    version="11-14", tag="GE-Proton11-14",
                ),
                ReleaseInfo(
                    source="winehq", runner_type="wine", version="11.23",
                    tag="Wine 11.23 Released",
                ),
                ReleaseInfo(
                    source="github:wine-ge-custom", runner_type="wine-ge",
                    version="8-26", tag="GE-Proton8-26",
                ),
            ),
        )
        installed = [
            Runner(
                id="ge-old", name="GE-Proton11-13", type="proton-ge",
                binary=Path("/bin/true"), version="1795427215-GE-Proton11-13",
            ),
            Runner(
                id="ge-current", name="GE-Proton11-14", type="proton-ge",
                binary=Path("/bin/true"), version="GE-Proton11-14",
            ),
            Runner(
                id="official-proton", name="Proton 11.0", type="proton",
                binary=Path("/bin/true"), version="11.0",
            ),
            Runner(
                id="wine-ge-proton8-26", name="Wine-GE proton8-26", type="wine-ge",
                binary=Path("/bin/true"),
                version="wine-8.0-3001-g39021e609a2 (Staging)",
            ),
            Runner(
                id="wine-system", name="Wine (system)", type="wine",
                binary=Path("/bin/true"), version="wine-11.0",
            ),
            Runner(
                id="wine-staging-kron4ek", name="Kron4ek Wine 11.0", type="wine",
                binary=Path("/bin/true"), version="11.0",
            ),
        ]
        comparisons = {
            item.runner_id: item.status for item in compare_installed(report, installed)
        }
        self.assertEqual(comparisons["ge-old"], "update-available")
        self.assertEqual(comparisons["ge-current"], "current")
        self.assertEqual(comparisons["wine-ge-proton8-26"], "current")
        self.assertEqual(comparisons["wine-system"], "update-available")
        self.assertNotIn("official-proton", comparisons)
        self.assertNotIn("wine-staging-kron4ek", comparisons)

    def test_catalog_report_is_offline_and_path_free(self):
        report = catalog_releases()
        self.assertTrue(report.offline)
        text = json.dumps(report.to_dict())
        self.assertNotIn("/home/", text)
        self.assertNotIn(str(Path.home()), text)
        checked, comparisons = check_installed([], offline=True)
        self.assertTrue(checked.offline)
        self.assertIn("Read-only check", describe_availability(checked, comparisons))

    def test_cli_available_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = Paths(root / "config", root / "data")
            settings = Settings(paths)
            discovery = Discovery(settings, paths)
            before = {item.relative_to(root): item.stat().st_mtime_ns for item in root.rglob("*")}
            emitted: list[Any] = []
            ctx = SimpleNamespace(
                settings=settings, discovery=discovery,
                emit=lambda data, _: emitted.append(data),
            )
            args = SimpleNamespace(
                action="available", offline=True, type=None, timeout=15.0,
            )
            cmd_runners(args, ctx)
            after = {item.relative_to(root): item.stat().st_mtime_ns for item in root.rglob("*")}
            self.assertEqual(before, after)
            self.assertTrue(emitted[-1]["read_only"])
            self.assertIn("report", emitted[-1])

    def test_parser_accepts_new_read_only_commands(self):
        parser = build_parser()
        self.assertEqual(
            parser.parse_args(["runners", "available", "--offline"]).action, "available",
        )
        self.assertEqual(
            parser.parse_args(["scripts", "inspect", "game.yml"]).action, "inspect",
        )
        self.assertEqual(
            parser.parse_args(["scripts", "import", "game.pol", "--dry-run"]).dry_run,
            True,
        )


if __name__ == "__main__":
    unittest.main()
