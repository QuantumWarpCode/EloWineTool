"""GTK 3 desktop interface for EloWineTool."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .catalog import filter_runners
from .cli import Context, build_doctor_report, describe_doctor_report
from .config_bridge import apply_changes, backup_if_exists, preview_changes
from .desktop_entries import (
    WRITE_ACTIONS,
    apply_plan as apply_desktop_entry_plan,
    build_plan as build_desktop_entry_plan,
    describe_plan as describe_desktop_entry_plan,
)
from .config_profiles import (
    create_profile,
    export_profile,
    import_preview,
    import_profile,
    profile_preview,
    read_profile,
)
from .covers import COVER_SIZE, cover_path, ensure_covers
from .dependency_suggestions import describe_suggestions, suggest
from .drive_manager import (
    apply_change as apply_drive_change,
    describe_change as describe_drive_change,
    list_drives,
    propose_add as propose_drive_add,
    propose_remove as propose_drive_remove,
)
from .fixes import apply_fix, load_recipes, open_recipe_in_editor, revert_fix, scan_fixes_dir
from .game_editor import relevant_game_fields
from .game_fields import build_game_changes, game_config_values, parse_bool
from .games import (
    ensure_game_prefix,
    import_apks,
    import_roms,
    import_steam,
    is_game_installed,
    make_game,
    scan_for_games,
)
from .installer_metadata import inspect_script, summarize_install_scripts
from .known_configs import (
    apply_known_config,
    apply_preview,
    build_changes,
    describe_import,
    describe_known_config,
    describe_resolved,
    import_known_config,
    read_known_config,
    resolve_targets,
)
from .launcher import build_game_command, expected_steam_launch_options, launch, run_prefix_tool
from .launcher_config import describe_view, views as launcher_config_views
from .launchers import LAUNCHERS, detect_launchers, import_launchers, launch_launcher
from .lutris_config import (
    apply_config as apply_lutris_config,
    describe as describe_lutris_config,
    list_configs as lutris_configs,
    propose_change as propose_lutris_change,
)
from .minecraft import detect_minecraft, import_minecraft
from .models import PREFIX_TYPES, PROTON_TYPES, Runner
from .steam_dependencies import SteamDependency, discover as discover_steam_dependencies
from .performance_profiles import (
    SYNC_MODES,
    apply_profile as apply_performance_profile,
    describe_apply as describe_performance_profile,
    normalize_profile,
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
from .prefix_fields import PREFIX_CONFIG_CHOICES, build_prefix_changes, prefix_config_values
from .prefix_health import collect_health
from .prefix_run import create_shortcut, describe_run, run_exe
from .prefix_templates import (
    apply_template,
    clone_prefix,
    describe_template_apply,
    template_from_prefix,
    template_verbs,
)
from .prefixes import create_prefix, delete_prefix
from .program_inventory import program_game, scan_programs
from .runner_availability import check_installed, describe_availability
from .protontricks import (
    apply_verbs as apply_protontricks_verbs,
    describe_verbs as describe_protontricks_verbs,
)
from .steam_config import (
    apply_options as apply_steam_options,
    propose_changes as propose_steam_changes,
    propose_mapping_changes as propose_steam_mapping_changes,
)
from .steam_owned import (
    API_KEY_URL,
    apply_owned_plan,
    build_owned_plan,
    detect_steam_id,
    fetch_owned_games,
    format_owned_plan,
)
from .updater import UpdatePackage, UpdateResult, download_update, install_update
from .utils import (
    EWTError,
    describe_command,
    expand,
    format_table,
    is_library_game,
    now_iso,
    steam_is_running,
    steam_launch_options,
)
from .winetricks import apply_verbs, describe_apply, list_verbs, normalize_verbs, save_verb_set


# Short, user-facing help for options whose behavior is not obvious from the
# label alone. These are advisory descriptions: they never change what a
# control does.
HELP: dict[str, str] = {
    "installed_filter": (
        "Hide metadata records for games that are not installed locally. "
        "This checkbox is shared by Home and Games."
    ),
    "launch_selected": "Launch the selected game. Not-installed library records cannot be launched.",
    "edit_selected": "Open the editor for the selected item. Hidden fields keep their stored values.",
    "game_import": (
        "Add game metadata to the Games tab. Imports never install, download, or "
        "change files owned by Steam or other launchers."
    ),
    "steam_import": "Read installed Steam app manifests and add their games to the library.",
    "steam_dependencies": (
        "Read-only list of Steam tools, runtimes and redistributables found in installed "
        "app manifests. These apps support games but are not game records."
    ),
    "refresh_dependencies": "Scan local Steam manifests again; this does not change Steam files.",
    "steam_owned_import": (
        "Read the full owned-game list from Steam with a browser-created Web API key. "
        "Creates inert metadata records for games that are not installed."
    ),
    "scan_folder": "Find standalone Windows games in a folder you choose.",
    "rom_import": "Add ROM files as RetroArch game metadata; ROMs are not downloaded.",
    "apk_import": "Add Android APK metadata for Waydroid or Lepton handoff.",
    "launcher_import": "Import individual games from detected launchers into the Games tab.",
    "minecraft_import": "Detect installed Java and Bedrock Minecraft editions.",
    "minecraft_detection": (
        "Read-only detector matching `ewt minecraft list`. It shows what is installed "
        "without adding library records, launching a game or downloading anything."
    ),
    "desktop_entry": (
        "Create or refresh a local .desktop file that launches the selected game "
        "through EloWineTool with an absolute command. Source-launcher entries are "
        "skipped; stale EloWineTool entries are backed up before being refreshed."
    ),
    "desktop_entries_all": (
        "Create missing desktop entries for all installed games and refresh "
        "EloWineTool entries that use a bare ewt command. Games that already have "
        "an entry from Steam, Lutris, Heroic, itch.io, Bottles, Minecraft or "
        "Waydroid are skipped so launch menus do not get duplicates."
    ),
    "runner": "Choose the installed runner used by this library record.",
    "type": "Choose whether this entry targets a Windows EXE, RetroArch ROM, or Android APK.",
    "file": "The existing local file for this game. Handoff records may not need a file.",
    "args": "Extra arguments passed to the game, or forwarded through the selected handoff.",
    "workdir": "Working directory used when launching a local executable.",
    "core": "Explicit RetroArch core. (auto) lets the configured RetroArch runner choose.",
    "prefix": "EloWineTool-managed Wine/Proton prefix associated with this game.",
    "steam_appid": (
        "Steam app ID used for Steam handoff, Protontricks, and matching imported "
        "library records. Find it in the game's Steam store URL."
    ),
    "steam_handoff": (
        "Launch the game through the Steam client by app ID. Runner and prefix fields "
        "then describe metadata only; EloWineTool does not start the executable directly."
    ),
    "protontricks": (
        "Use protontricks-launch with this game's Steam app ID. Requires a Proton "
        "runner and cannot be combined with Steam handoff or a custom launch command."
    ),
    "protontricks_verbs": (
        "Space-separated winetricks verbs. The Apply verbs action previews and runs "
        "them through Protontricks; save the game first to keep them for later."
    ),
    "launch_command": (
        "External launcher handoff, for example 'lutris rungameid 12'. "
        "This replaces direct EloWineTool execution."
    ),
    "wrapper": (
        "Override the global wrapper setting: use the global preference, always "
        "enable this wrapper, or never enable it."
    ),
    "gamescope_args": (
        "Arguments passed to Gamescope when it wraps this game. For Steam handoff, "
        "put Gamescope in Steam's own Launch Options instead."
    ),
    "waydroid_package": "Android package ID used by the Waydroid handoff.",
    "lepton_context": "Lepton container/context identifier used by the Android handoff.",
    "umu_gameid": (
        "Optional UMU game ID for Proton launches. Leave blank to let the runner "
        "and Steam app ID choose the default."
    ),
    "env": (
        "Environment variables, one KEY=value per line. Blank lines and comments "
        "are ignored; values are passed to the launch environment."
    ),
    "cover": "Optional local image path or URL used for the Home cover grid.",
    "source": "Import source recorded on this game. It is metadata, not a runner.",
    "notes": "Free-form notes stored with the game record.",
    "controller": (
        "Advisory controller metadata only. Configure Steam Input or Gamescope in "
        "their own tools; existing Gamescope wrappers and Steam Launch Options remain "
        "the real handoff controls."
    ),
    "steam_id64": (
        "Public 64-bit Steam account ID. It is suggested from local Steam login "
        "data when available, or you can copy it from your Steam profile URL."
    ),
    "api_key": (
        "Personal Steam Web API key. It is masked here, sent only to Steam as an "
        "HTTPS header, and never saved or logged by EloWineTool."
    ),
    "launcher_scope": (
        "This tab lists launcher apps and storefront clients. Import individual "
        "games from a launcher into the Games tab."
    ),
    "launcher_import_one": "Import individual games from the selected launcher only.",
    "refresh_launchers": "Rescan the system for launcher apps; no launcher files are changed.",
    "runner_filters": "Filters apply only to the runner list on this tab.",
    "refresh_discovery": "Rescan installed runners and refresh the bundled catalog list.",
    "toggle_runner": "Enable or disable the selected runner for EloWineTool launches.",
    "runner_details": "Show the selected runner's path, version, and capabilities.",
    "check_available": (
        "Read-only upstream availability check. It reports versions only; it never "
        "downloads, installs, or removes anything."
    ),
    "prefix_scope": (
        "Actions here use the prefix selected in the Prefixes sub-tab. Other sub-tabs "
        "explain their own selections."
    ),
    "repair": "Run 'wineboot -u' in the selected prefix to refresh Wine/Proton internals.",
    "run_exe": "Preview and run an EXE inside a managed prefix.",
    "prefix_shortcut": (
        "Create a desktop shortcut that runs an EXE through this prefix. "
        "This is different from a game desktop entry."
    ),
    "program_shortcut": "Create a desktop shortcut for the selected program discovered in a prefix.",
    "template_scope": (
        "Save from prefix and Clone prefix use the prefix selected on the Prefixes "
        "sub-tab. Apply to prefix also needs a template selected here."
    ),
    "template_verbs": (
        "Attach a saved verb set or type extra verbs separated by spaces. Applying "
        "a template records pending verbs but does not install them."
    ),
    "backup": (
        "Backups are written only to a location you choose outside the repository. "
        "Restores target EloWineTool-managed prefixes only."
    ),
    "dll_overrides": "Wine DLL overrides in native,builtin form, separated by commas.",
    "renderer": "Graphics backend preference stored with the prefix configuration.",
    "audio": "Audio backend preference stored with the prefix configuration.",
    "sync": "Synchronization mode used by supported Wine/Proton builds.",
    "dxvk": "Record that DXVK should be available for this prefix's Windows games.",
    "vkd3d": "Record that VKD3D should be available for this prefix's DirectX 12 games.",
    "virtual_desktop": (
        "Wine virtual desktop size such as 1280x720, or blank to use the game's "
        "own fullscreen behavior."
    ),
    "verb_browser": (
        "Browse locally known winetricks verbs, select several, save a set, or apply "
        "them with preview and confirmation."
    ),
    "quick_verbs": (
        "Type space-separated winetricks verbs directly. A command preview and "
        "confirmation are shown before anything is applied."
    ),
    "saved_verbs": (
        "Saved sets load into the selection. Selected verbs plus anything typed "
        "manually are applied."
    ),
    "download_column": "yes means winetricks may fetch files when this verb is applied.",
    "profile_fields": (
        "Performance presets reuse the same wrapper and environment fields as games. "
        "Applying a preset shows a preview and creates a backup first."
    ),
    "profile_selection": (
        "Apply to game and Apply to prefix use the current selection on the Games "
        "or Prefixes tab. Apply globally changes default preferences."
    ),
    "config_refresh": (
        "Rescan Lutris, launcher config views, saved performance profiles and imported known configs."
    ),
    "known_configs": (
        "Path-free launcher fix metadata shared with the CLI. Importing is inert; "
        "applying resolves local Lutris/Steam configs, shows their diff and writes "
        "through the backup/confirm bridge."
    ),
    "known_config_import": (
        "Load a local .json known config. Secrets, absolute paths and unknown fields "
        "are refused; the library state is backed up before a new record is stored."
    ),
    "fix_scope": (
        "Fix recipes are curated local metadata. Review the recipe before applying "
        "it; application shows a dry-run preview and asks for confirmation."
    ),
    "suggest_scope": "Suggestions use the current game or prefix selection and are advisory only.",
    "fix_history": "Read-only list of applied fixes, matching `ewt fixes applied`.",
    "review_fix": "Mark a recipe reviewed and enable it for application.",
    "settings_scope": (
        "Global preferences live here. Game import actions now live on the Games tab."
    ),
    "folders": "Directory used by EloWineTool. Type an existing path, then save settings.",
    "gamescope_default": (
        "Enable Gamescope by default for new games where the wrapper is relevant. "
        "Per-game wrapper overrides win this setting."
    ),
    "umu": (
        "Use UMU to launch compatible Proton games. Per-game UMU IDs and runner "
        "support still apply."
    ),
    "update": (
        "Check GitHub, then download and reinstall EloWineTool after confirmation. "
        "Restart the app when it finishes."
    ),
    "doctor": "Read-only setup report matching `ewt doctor`; it changes nothing.",
    "sidebar": (
        "Sidebar navigation replaces the old tab strip. Library holds the game views, "
        "Sources holds launchers and dependencies, and Tools holds configuration, fixes "
        "and settings."
    ),
    "search": "Filter the current game list by name, runner or source. Read-only.",
    "gear_menu": (
        "Deeper menu for less common actions: imports, known configs, doctor, fix tools "
        "and presentation options. Actions keep their normal preview and confirmation steps."
    ),
    "game_tile": (
        "The whole cover-and-title box is clickable. Double-click launches; right-click "
        "opens a menu with Launch, Edit configuration and related game actions."
    ),
    "game_bar": (
        "Details for the selected game. Right-click the title for the same game menu "
        "used by cover tiles."
    ),
    "steam_options": (
        "Edit or sync Steam Launch Options for library games. Steam must be fully "
        "exited because it can overwrite changes when it closes."
    ),
    "portability": (
        "Export or import a portable config profile. Writes show a preview and "
        "choose their own destination outside the repository."
    ),
}

GAME_FIELD_HELP: dict[str, str] = {
    "name": "Display name stored in the library. It does not change the game's own files.",
    "kind": HELP["type"],
    "path": HELP["file"],
    "runner_id": HELP["runner"],
    "args": HELP["args"],
    "workdir": HELP["workdir"],
    "core_id": HELP["core"],
    "prefix_id": HELP["prefix"],
    "steam_appid": HELP["steam_appid"],
    "launch_via_steam": HELP["steam_handoff"],
    "protontricks": HELP["protontricks"],
    "protontricks_verbs": HELP["protontricks_verbs"],
    "launch_command": HELP["launch_command"],
    "wrapper_gamemode": HELP["wrapper"],
    "wrapper_gamescope": HELP["wrapper"],
    "wrapper_mangohud": HELP["wrapper"],
    "gamescope_args": HELP["gamescope_args"],
    "waydroid_package": HELP["waydroid_package"],
    "lepton_context": HELP["lepton_context"],
    "umu_gameid": HELP["umu_gameid"],
    "env": HELP["env"],
    "cover": HELP["cover"],
    "source": HELP["source"],
    "notes": HELP["notes"],
    "controller": HELP["controller"],
}


def game_row(game: dict[str, Any], runner: Runner | None) -> list[str]:
    """Build a games-list row whose first column is the stable game ID."""
    target = game.get("exe") or game.get("rom") or game.get("apk") or "-"
    return [
        game["id"],
        game["name"],
        runner.name if runner else game.get("runner_id") or "-",
        game.get("prefix_id") or "-",
        target,
        game.get("source", ""),
        "Installed" if is_game_installed(game) else "Not installed",
    ]


def main(argv: list[str] | None = None) -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gtk
    except (ImportError, ValueError) as exc:
        print(f"GTK 3 is required for the GUI: {exc}", file=sys.stderr)
        return 1
    app = App()
    app.show_all()
    Gtk.main()
    return 0


class App:
    def __init__(self) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.Pango = Pango
        self.ctx = Context()
        self.window = Gtk.ApplicationWindow(title=f"EloWineTool {__version__}")
        self.window.set_default_size(
            int(self.ctx.settings.get("ui.window_width", 1120)),
            int(self.ctx.settings.get("ui.window_height", 720)),
        )
        self.window.connect("destroy", lambda *_: Gtk.main_quit())

        # A Lutris-like shell: header bar, grouped sidebar, one central stack
        # and a revealable detail bar at the bottom. The old nine tab labels
        # are gone; the sidebar is the only primary navigation.
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.sidebar_rows: dict[str, Any] = {}
        self.sidebar_ids: dict[Any, str] = {}
        self.selected_game_id: str | None = None

        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.log_buffer = self.log_view.get_buffer()
        log_scrolled = Gtk.ScrolledWindow()
        log_scrolled.add(self.log_view)
        log_scrolled.set_min_content_height(110)

        self._build_header_bar()
        sidebar = self._build_sidebar()
        game_bar = self._build_game_bar()

        main_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.sidebar_revealer = Gtk.Revealer()
        self.sidebar_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
        self.sidebar_revealer.set_reveal_child(True)
        self.sidebar_revealer.add(sidebar)
        main_box.pack_start(self.sidebar_revealer, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.pack_start(self.stack, True, True, 0)
        self.game_bar_revealer = Gtk.Revealer()
        self.game_bar_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.game_bar_revealer.set_reveal_child(False)
        self.game_bar_revealer.add(game_bar)
        content.pack_start(self.game_bar_revealer, False, False, 0)
        main_box.pack_start(content, True, True, 0)

        self.main_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        self.main_paned.pack1(main_box, True, False)
        self.main_paned.pack2(log_scrolled, False, False)
        self.main_paned.set_position(520)
        self.window.add(self.main_paned)

        self._build_home_tab()
        self._build_games_tab()
        self._build_dependencies_tab()
        self._build_launchers_tab()
        self._build_runners_tab()
        self._build_prefixes_tab()
        self._build_config_tab()
        self._build_fixes_tab()
        self._build_settings_tab()

        self.log("Ready. Use the sidebar to navigate; right-click a game cover for its menu.")
        self.refresh_all()
        self.select_page("home")

    # -- helpers -------------------------------------------------------
    def show_all(self) -> None:
        self.window.show_all()

    def log(self, message: str) -> None:
        def append() -> None:
            end = self.log_buffer.get_end_iter()
            self.log_buffer.insert(end, str(message) + "\n")
            self.log_view.scroll_to_iter(self.log_buffer.get_end_iter(), 0.0, False, 0.0, 0.0)

        self.GLib.idle_add(append)

    def async_task(self, func: Callable[[], Any], done: Callable[[Any], None] | None = None) -> None:
        def worker() -> None:
            try:
                result = func()
            except Exception as exc:  # noqa: BLE001 - GUI must never crash on a task error
                self.log(f"ERROR: {exc}")
                result = None
            if done:
                self.GLib.idle_add(done, result)

        threading.Thread(target=worker, daemon=True).start()

    def show_error(self, message: str) -> None:
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window, flags=0,
            message_type=self.Gtk.MessageType.ERROR,
            buttons=self.Gtk.ButtonsType.OK, text=str(message),
        )
        dialog.run()
        dialog.destroy()

    def show_info(self, message: str) -> None:
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window, flags=0,
            message_type=self.Gtk.MessageType.INFO,
            buttons=self.Gtk.ButtonsType.OK, text=str(message),
        )
        dialog.run()
        dialog.destroy()

    def confirm_action(self, title: str, text: str) -> bool:
        """Ask before running a user-visible action (not a config write)."""
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window, flags=0,
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.OK_CANCEL, text=f"{title}\n\n{text}",
        )
        result = dialog.run()
        dialog.destroy()
        return result == self.Gtk.ResponseType.OK

    def confirm_changes(self, preview: str) -> bool:
        """Show a scrollable diff and ask before writing external config."""
        Gtk = self.Gtk
        dialog = Gtk.Dialog(
            title="Confirm configuration changes", transient_for=self.window, modal=True,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        label = Gtk.Label(
            label="Review the changes before writing. Existing files are backed up when modified.",
            xalign=0.0,
        )
        label.set_line_wrap(True)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD)
        view.get_buffer().set_text(preview or "(no changes)")
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(view)
        scrolled.set_min_content_height(240)
        content = dialog.get_content_area()
        content.add(label)
        content.add(scrolled)
        dialog.set_default_size(760, 520)
        dialog.show_all()
        result = dialog.run()
        dialog.destroy()
        return result == Gtk.ResponseType.OK

    def _ask_text(self, title: str, label: str, default: str = "") -> str | None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        entry = Gtk.Entry(text=default)
        entry.set_width_chars(40)
        content = dialog.get_content_area()
        content.add(Gtk.Label(label=label, xalign=0.0))
        content.add(entry)
        dialog.show_all()
        result = dialog.run()
        text = entry.get_text().strip()
        dialog.destroy()
        return text if result == Gtk.ResponseType.OK and text else None

    def _ask_file(self, title: str, save: bool = False) -> Path | None:
        """Ask for a file path outside the app's own data directory."""
        Gtk = self.Gtk
        action = Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN
        label = Gtk.STOCK_SAVE if save else Gtk.STOCK_OPEN
        dialog = Gtk.FileChooserDialog(
            title=title, transient_for=self.window, action=action,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            label, Gtk.ResponseType.OK,
        )
        dialog.set_do_overwrite_confirmation(True)
        result = dialog.run()
        filename = dialog.get_filename()
        dialog.destroy()
        return Path(filename) if result == Gtk.ResponseType.OK and filename else None

    @staticmethod
    def _buffer_text(view: Any) -> str:
        buffer = view.get_buffer()
        start, end = buffer.get_bounds()
        return buffer.get_text(start, end, True)

    def button(
        self, label: str, callback: Callable[[Any], None], tooltip: str | None = None,
    ) -> Any:
        widget = self.Gtk.Button(label=label)
        widget.connect("clicked", callback)
        if tooltip:
            widget.set_tooltip_text(tooltip)
        return widget

    @staticmethod
    def hint(text: str) -> Any:
        """A wrapped, left-aligned descriptor for non-obvious controls."""
        from gi.repository import Gtk

        label = Gtk.Label(label=text, xalign=0.0)
        label.set_line_wrap(True)
        return label

    @staticmethod
    def help(widget: Any, key: str) -> Any:
        """Attach a shared help string to a widget and return it."""
        widget.set_tooltip_text(HELP[key])
        return widget

    def menu_button(
        self, label: str, items: list[tuple[str, Callable[[Any], None], str]],
        tooltip: str | None = None,
    ) -> Any:
        """A toolbar button that groups related actions without crowding the bar."""
        Gtk = self.Gtk
        button = Gtk.MenuButton(label=label)
        if tooltip:
            button.set_tooltip_text(tooltip)
        menu = Gtk.Menu()
        for item_label, callback, tooltip in items:
            item = Gtk.MenuItem(label=item_label)
            item.set_tooltip_text(tooltip)
            item.connect("activate", callback)
            menu.append(item)
        menu.show_all()
        button.set_popup(menu)
        return button

    def make_tree(self, columns: list[str], types: list[type]) -> tuple[Any, Any]:
        store = self.Gtk.ListStore(*types)
        view = self.Gtk.TreeView(model=store)
        for index, title in enumerate(columns):
            renderer = self.Gtk.CellRendererText()
            view.append_column(self.Gtk.TreeViewColumn(title, renderer, text=index))
        return store, view

    def selected(self, tree: Any) -> Any | None:
        model, iterator = tree.get_selection().get_selected()
        if iterator is None:
            return None
        return model[iterator]

    def choice_combo(self, options: list[tuple[str, str]], active: str | None = None) -> Any:
        combo = self.Gtk.ComboBoxText()
        for value, label in options:
            combo.append(value, label)
        if active and any(value == active for value, _ in options):
            combo.set_active_id(active)
        elif options:
            combo.set_active(0)
        return combo

    def runner_options(self, kinds: set[str] | None = None) -> list[tuple[str, str]]:
        return [
            (runner.id, f"{runner.type_label}: {runner.display_name}")
            for runner in self.ctx.runners
            if runner.installed and runner.enabled and (kinds is None or runner.type in kinds)
        ]

    def refresh_all(self) -> None:
        self.refresh_home()
        self.refresh_games()
        self.refresh_dependencies()
        self.refresh_launchers()
        self.refresh_runners()
        self.refresh_prefixes()
        self.refresh_config()
        self.refresh_fixes()
        self.refresh_settings()

    # -- Shell: header bar, sidebar, detail bar ------------------------
    def _icon_image(self, name: str) -> Any:
        return self.Gtk.Image.new_from_icon_name(name, self.Gtk.IconSize.MENU)

    def _build_header_bar(self) -> None:
        Gtk = self.Gtk
        header = Gtk.HeaderBar(show_close_button=True)
        header.set_title(f"EloWineTool {__version__}")
        header.set_subtitle("Local-first Wine / Proton game launcher")

        add_button = Gtk.MenuButton(tooltip_text="Add or import games")
        add_button.add(self._icon_image("list-add-symbolic"))
        add_menu = Gtk.Menu()
        for label, callback, tooltip in (
            ("Add game manually", self.on_add_game, "Add a game record manually"),
            ("Import installed Steam games", self.on_import_steam, HELP["steam_import"]),
            ("Import owned Steam games...", self.on_import_steam_owned, HELP["steam_owned_import"]),
            ("Scan folder...", self.on_scan_folder, HELP["scan_folder"]),
            ("Import ROMs...", self.on_import_roms, HELP["rom_import"]),
            ("Import APKs...", self.on_import_apks, HELP["apk_import"]),
            ("Import launcher games", self.on_import_launchers, HELP["launcher_import"]),
            ("Import Minecraft", self.on_import_minecraft, HELP["minecraft_import"]),
        ):
            item = Gtk.MenuItem(label=label)
            item.set_tooltip_text(tooltip)
            item.connect("activate", callback)
            add_menu.append(item)
        add_menu.show_all()
        add_button.set_popup(add_menu)
        header.pack_start(add_button)

        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        search_box.get_style_context().add_class("linked")
        self.search_entry = Gtk.SearchEntry(placeholder_text="Search games", width_chars=28)
        self.search_entry.set_tooltip_text(HELP["search"])
        self.search_entry.connect("search-changed", self.on_search_changed)
        search_box.pack_start(self.search_entry, True, True, 0)
        filter_button = Gtk.MenuButton(tooltip_text="View filters")
        filter_button.add(self._icon_image("edit-find-symbolic"))
        filter_menu = Gtk.Menu()
        self.header_installed_item = Gtk.CheckMenuItem(label="Show only installed")
        self.header_installed_item.set_active(True)
        self.header_installed_item.connect("toggled", self.on_header_installed_toggled)
        filter_menu.append(self.header_installed_item)
        filter_menu.show_all()
        filter_button.set_popup(filter_menu)
        search_box.pack_start(filter_button, False, False, 0)
        header.set_custom_title(search_box)

        self.view_toggle = Gtk.Button(tooltip_text="Switch between cover grid and game list")
        self.view_toggle.add(self._icon_image("view-list-symbolic"))
        self.view_toggle.connect("clicked", self.on_toggle_view)
        header.pack_end(self.view_toggle)

        gear = Gtk.MenuButton(tooltip_text=HELP["gear_menu"])
        gear.add(self._icon_image("preferences-system-symbolic"))
        gear.set_popover(self._build_gear_popover())
        header.pack_end(gear)

        self.header_bar = header
        self.window.set_titlebar(header)

    def _build_gear_popover(self) -> Any:
        """Collect the less common actions into one Lutris-style menu."""
        Gtk = self.Gtk
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(8)
        box.set_size_request(280, -1)
        sections = (
            ("Presentation", (
                ("Toggle sidebar", self.on_toggle_sidebar, "Show or hide the navigation sidebar"),
                ("Toggle log pane", self.on_toggle_log, "Show or hide the activity log"),
                ("Switch grid / list", self.on_toggle_view, "Switch between cover grid and game list"),
            )),
            ("Library", (
                ("Add game manually", self.on_add_game, "Add a game record manually"),
                ("Import installed Steam games", self.on_import_steam, HELP["steam_import"]),
                ("Import owned Steam games...", self.on_import_steam_owned, HELP["steam_owned_import"]),
                ("Scan folder...", self.on_scan_folder, HELP["scan_folder"]),
                ("Import ROMs...", self.on_import_roms, HELP["rom_import"]),
                ("Import APKs...", self.on_import_apks, HELP["apk_import"]),
                ("Import launcher games", self.on_import_launchers, HELP["launcher_import"]),
                ("Import Minecraft", self.on_import_minecraft, HELP["minecraft_import"]),
                ("Detect Minecraft", self.on_detect_minecraft, HELP["minecraft_detection"]),
            )),
            ("Known configs", (
                ("Refresh known configs", self.on_refresh_known_configs, HELP["config_refresh"]),
                ("Import known config file", self.on_import_known_config, HELP["known_config_import"]),
                ("Apply selected known config", self.on_apply_known_config, "Preview and apply local launcher changes"),
                ("Remove selected known config", self.on_remove_known_config, "Remove an imported record after confirmation"),
            )),
            ("Tools", (
                ("Run doctor", self.on_doctor_report, HELP["doctor"]),
                ("Applied fix history", self.on_fix_history, HELP["fix_history"]),
                ("Open fixes folder", self.on_open_fixes_folder, "Open the configured fixes directory"),
                ("Export portable config", self.on_export_config, "Export settings and library metadata"),
                ("Import portable config", self.on_import_config, "Import a portable config after a preview"),
                ("Check & install update", self.on_update_from_github, HELP["update"]),
            )),
            ("Help", (
                ("Preferences", self.on_open_settings, "Open the Settings page"),
                ("About EloWineTool", self.on_about, "Version and safety summary"),
            )),
        )
        for title, actions in sections:
            heading = Gtk.Label(label=title, xalign=0.0)
            heading.set_markup(f"<b>{title}</b>")
            box.pack_start(heading, False, False, 4)
            for text, callback, tooltip in actions:
                button = Gtk.ModelButton(text=text)
                button.set_tooltip_text(tooltip)
                button.connect("clicked", callback)
                box.pack_start(button, False, False, 0)
            box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        popover.add(box)
        return popover

    def _build_sidebar(self) -> Any:
        Gtk = self.Gtk
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.connect("row-selected", self.on_sidebar_row_selected)
        self.sidebar_list = listbox
        groups = (
            ("Library", (
                ("home", "Home", "go-home-symbolic"),
                ("games", "Games", "applications-games-symbolic"),
            )),
            ("Sources", (
                ("dependencies", "Dependencies", "package-symbolic"),
                ("launchers", "Launchers", "system-run-symbolic"),
            )),
            ("Systems", (
                ("runners", "Runners", "emblem-system-symbolic"),
                ("prefixes", "Prefixes", "folder-symbolic"),
            )),
            ("Tools", (
                ("config", "Config", "preferences-other-symbolic"),
                ("fixes", "Fixes", "tools-symbolic"),
                ("settings", "Settings", "preferences-system-symbolic"),
            )),
        )
        for group, pages in groups:
            heading = Gtk.Label(label=group, xalign=0.0)
            heading.set_markup(f"<b>{group}</b>")
            heading_row = Gtk.ListBoxRow()
            heading_row.set_selectable(False)
            heading_row.add(heading)
            listbox.add(heading_row)
            for page_id, label, icon_name in pages:
                row = Gtk.ListBoxRow()
                row.set_tooltip_text(HELP["sidebar"])
                box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                box.set_border_width(4)
                box.pack_start(self._icon_image(icon_name), False, False, 0)
                box.pack_start(Gtk.Label(label=label, xalign=0.0), True, True, 0)
                row.add(box)
                listbox.add(row)
                self.sidebar_rows[page_id] = row
                self.sidebar_ids[row] = page_id
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(listbox)
        scrolled.set_size_request(190, -1)
        scrolled.get_style_context().add_class("sidebar")
        return scrolled

    def _add_page(self, page_id: str, widget: Any) -> None:
        self.stack.add_named(widget, page_id)

    def select_page(self, page_id: str) -> None:
        """Switch the central stack and keep the sidebar selection in sync."""
        row = self.sidebar_rows.get(page_id)
        if row is None:
            return
        self._selecting_page = True
        try:
            self.sidebar_list.select_row(row)
        finally:
            self._selecting_page = False
        self.stack.set_visible_child_name(page_id)
        self._update_view_toggle()

    def on_sidebar_row_selected(self, _listbox: Any, row: Any) -> None:
        if row is None or getattr(self, "_selecting_page", False):
            return
        page_id = self.sidebar_ids.get(row)
        if page_id:
            self.stack.set_visible_child_name(page_id)
            self._update_view_toggle()

    def _update_view_toggle(self) -> None:
        button = getattr(self, "view_toggle", None)
        if button is None:
            return
        icon = "view-grid-symbolic" if self.stack.get_visible_child_name() == "games" else "view-list-symbolic"
        button.set_image(self._icon_image(icon))

    def on_toggle_view(self, _widget: Any = None) -> None:
        target = "games" if self.stack.get_visible_child_name() == "home" else "home"
        self.select_page(target)

    def on_toggle_sidebar(self, _widget: Any = None) -> None:
        reveal = not self.sidebar_revealer.get_reveal_child()
        self.sidebar_revealer.set_reveal_child(reveal)
        self.log("Sidebar " + ("shown" if reveal else "hidden"))

    def on_toggle_log(self, _widget: Any = None) -> None:
        child = self.main_paned.get_child2()
        visible = not child.get_visible()
        child.set_visible(visible)
        self.log("Log pane " + ("shown" if visible else "hidden"))

    def on_open_settings(self, _widget: Any = None) -> None:
        self.select_page("settings")

    def on_about(self, _widget: Any = None) -> None:
        self.show_info(
            f"EloWineTool {__version__}\n\n"
            "A local-first launcher for Wine, Proton and emulator games.\n"
            "No telemetry or account storage. External config writes always preview, "
            "back up and ask for confirmation."
        )

    def _search_text(self) -> str:
        entry = getattr(self, "search_entry", None)
        return entry.get_text().strip().lower() if entry is not None else ""

    @staticmethod
    def _game_matches_search(game: dict[str, Any], text: str) -> bool:
        if not text:
            return True
        haystack = " ".join(
            str(game.get(key) or "")
            for key in ("name", "source", "kind", "runner_id", "notes")
        )
        return text in haystack.lower()

    def on_search_changed(self, _entry: Any = None) -> None:
        self.refresh_home()
        self.refresh_games()

    def on_header_installed_toggled(self, item: Any) -> None:
        if getattr(self, "_syncing_installed_filter", False):
            return
        checkbox = getattr(self, "home_installed_filter", None)
        if checkbox is not None:
            checkbox.set_active(item.get_active())

    def _build_game_bar(self) -> Any:
        Gtk = self.Gtk
        bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        bar.set_border_width(8)
        title_event = Gtk.EventBox()
        self.game_bar_title = Gtk.Label(label="", xalign=0.0)
        self.game_bar_title.set_ellipsize(self.Pango.EllipsizeMode.END)
        title_event.add(self.game_bar_title)
        title_event.connect("button-press-event", self.on_game_bar_title_press)
        bar.pack_start(title_event, False, False, 0)
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.pack_start(
            self.button("Launch", self.on_game_bar_launch, HELP["launch_selected"]),
            False, False, 0,
        )
        actions.pack_start(
            self.button("Edit configuration", self.on_game_bar_edit, HELP["edit_selected"]),
            False, False, 0,
        )
        self.game_bar_meta = Gtk.Label(label="", xalign=0.0)
        actions.pack_start(self.game_bar_meta, False, False, 0)
        bar.pack_start(actions, False, False, 0)
        return bar

    def _update_game_bar(self, game_id: str | None) -> None:
        self.selected_game_id = game_id or None
        revealer = getattr(self, "game_bar_revealer", None)
        if revealer is None:
            return
        game = self.ctx.store.get_game(self.selected_game_id) if self.selected_game_id else None
        revealer.set_reveal_child(bool(game))
        if not game:
            return
        escaped = self.GLib.markup_escape_text(str(game.get("name") or ""))
        self.game_bar_title.set_markup(f"<span font_desc='16'><b>{escaped}</b></span>")
        runner = next((r for r in self.ctx.runners if r.id == game.get("runner_id")), None)
        source = str(game.get("source") or "local library")
        label = f"{runner.type_label if runner else 'no runner'}  ·  {source}"
        self.game_bar_meta.set_text(self.GLib.markup_escape_text(label))

    @staticmethod
    def _event_button(event: Any) -> int:
        """Read a button number from either a plain int or a Gdk event struct."""
        button = getattr(event, "button", None)
        return int(getattr(button, "button", button) or 0)

    def on_game_bar_title_press(self, _widget: Any, event: Any) -> bool:
        if self._event_button(event) != 3 or not self.selected_game_id:
            return False
        self._game_context_menu(self.selected_game_id, event)
        return True

    def on_game_bar_launch(self, _widget: Any = None) -> None:
        if self.selected_game_id:
            self.launch_game_id(self.selected_game_id)

    def on_game_bar_edit(self, _widget: Any = None) -> None:
        if self.selected_game_id:
            self.edit_game_id(self.selected_game_id)

    def _game_context_menu(self, game_id: str, event: Any) -> None:
        Gtk = self.Gtk
        menu = Gtk.Menu()
        for label, callback in (
            ("Launch", lambda *_: self.launch_game_id(game_id)),
            ("Edit configuration", lambda *_: self.edit_game_id(game_id)),
            ("Open game folder", lambda *_: self._open_game_folder(game_id)),
            ("Copy game ID", lambda *_: self._copy_game_id(game_id)),
        ):
            item = Gtk.MenuItem(label=label)
            item.connect("activate", callback)
            menu.append(item)
        menu.show_all()
        menu.popup(None, None, None, None, self._event_button(event), event.time)
        self.game_context_menu = menu

    def _open_game_folder(self, game_id: str) -> None:
        game = self.ctx.store.get_game(game_id)
        if not game:
            return
        target = next((game.get(key) for key in ("exe", "rom", "apk") if game.get(key)), None)
        path = expand(Path(str(target))).parent if target else None
        if not path or not path.is_dir():
            self.show_error("No local game folder is recorded for this game")
            return
        if not shutil.which("xdg-open"):
            self.show_info(f"Game folder: {path}")
            return
        subprocess.Popen(
            ["xdg-open", str(path)], start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        )
        self.log(f"Opened game folder: {path}")

    def _copy_game_id(self, game_id: str) -> None:
        clipboard = self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(game_id, -1)
        clipboard.store()
        self.log(f"Copied game ID {game_id}")

    # -- Home ----------------------------------------------------------
    def _build_home_tab(self) -> None:
        Gtk = self.Gtk
        GdkPixbuf = self.GdkPixbuf
        # Store: stable game ID, name, cover pixbuf. It remains the backing
        # model so the read-only refresh checks keep one row shape.
        self.home_store = Gtk.ListStore(str, str, GdkPixbuf.Pixbuf.__gtype__)
        self.home_flow = Gtk.FlowBox()
        self.home_flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.home_flow.set_min_children_per_line(2)
        self.home_flow.set_max_children_per_line(8)
        self.home_flow.set_row_spacing(12)
        self.home_flow.set_column_spacing(10)
        self.home_flow.set_homogeneous(True)
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(self.home_flow)
        self.home_view = self.home_flow

        placeholder = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, *COVER_SIZE)
        placeholder.fill(0x303030FF)
        self.home_placeholder = placeholder

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.pack_start(
            self.button("Launch selected", self.on_launch_home, HELP["launch_selected"]),
            False, False, 0,
        )
        toolbar.pack_start(
            self.button("Edit selected", self.on_edit_home, HELP["edit_selected"]),
            False, False, 0,
        )
        box.pack_start(toolbar, False, False, 0)
        box.pack_start(self.hint(HELP["game_tile"]), False, False, 0)
        self.home_installed_filter = Gtk.CheckButton(label="Show only installed")
        self.home_installed_filter.set_active(True)
        self.home_installed_filter.set_tooltip_text(HELP["installed_filter"])
        self.home_installed_filter.connect("toggled", self.on_game_installed_filter_changed)
        box.pack_start(self.home_installed_filter, False, False, 0)
        box.pack_start(scrolled, True, True, 0)
        self._add_page("home", box)

    def _make_game_tile(self, game_id: str, name: str, pixbuf: Any) -> Any:
        """A whole cover-and-title box, like a Lutris game tile."""
        Gtk = self.Gtk
        tile = Gtk.EventBox()
        tile.set_tooltip_text(HELP["game_tile"])
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.set_border_width(6)
        image = Gtk.Image.new_from_pixbuf(pixbuf)
        image.set_size_request(*COVER_SIZE)
        image.ewt_game_id = game_id
        label = Gtk.Label(label=name, xalign=0.5)
        label.set_ellipsize(self.Pango.EllipsizeMode.END)
        label.set_max_width_chars(24)
        inner.pack_start(image, False, False, 0)
        inner.pack_start(label, False, False, 0)
        tile.add(inner)
        tile.connect("button-press-event", self.on_game_tile_button_press, game_id)
        return tile

    def _cover_pixbuf(self, path: Path | None) -> Any | None:
        if not path:
            return None
        try:
            return self.GdkPixbuf.Pixbuf.new_from_file_at_scale(
                str(path), COVER_SIZE[0], COVER_SIZE[1], True
            )
        except Exception:  # noqa: BLE001 - a bad image should not break the grid
            return None

    def refresh_home(self) -> None:
        self.home_store.clear()
        flow = getattr(self, "home_flow", None)
        if flow is not None:
            for child in list(flow.get_children()):
                flow.remove(child)
        pending: list[dict[str, Any]] = []
        installed_only = self.home_installed_filter.get_active()
        text = getattr(self, "_search_text", lambda: "")()
        matches = getattr(self, "_game_matches_search", lambda game, value: True)
        for game in self.ctx.store.games().values():
            if not is_library_game(game):
                continue
            if installed_only and not is_game_installed(game):
                continue
            if not matches(game, text):
                continue
            path = cover_path(game, self.ctx.paths)
            pixbuf = self._cover_pixbuf(path) or self.home_placeholder
            self.home_store.append([game["id"], game["name"], pixbuf])
            if flow is not None:
                flow.add(self._make_game_tile(str(game["id"]), str(game["name"]), pixbuf))
            if not path and is_game_installed(game):
                pending.append(game)
        if flow is not None:
            flow.show_all()
        if not pending:
            check = getattr(self, "_check_selected_game", None)
            if check:
                check()
            return

        def task() -> dict[str, Path | None]:
            return ensure_covers(pending, self.ctx.paths)

        def done(results: dict[str, Path | None] | None) -> None:
            for game_id, path in (results or {}).items():
                pixbuf = self._cover_pixbuf(path)
                if not pixbuf:
                    continue
                for row in self.home_store:
                    if row[0] == game_id:
                        row[2] = pixbuf
                        break
                if flow is not None:
                    for child in flow.get_children():
                        outer = child.get_child()
                        inner = outer.get_children()[0] if outer else None
                        image = inner.get_children()[0] if inner else None
                        if image is not None and getattr(image, "ewt_game_id", None) == game_id:
                            image.set_from_pixbuf(pixbuf)
                            break
            self._check_selected_game()

        self.async_task(task, done)

    def _check_selected_game(self) -> None:
        selected = getattr(self, "selected_game_id", None)
        if selected and hasattr(self.ctx.store, "get_game") and not self.ctx.store.get_game(selected):
            self._update_game_bar(None)

    def _selected_home_game_id(self) -> str | None:
        flow = getattr(self, "home_flow", None)
        if flow is not None:
            for child in flow.get_selected_children():
                outer = child.get_child()
                inner = outer.get_children()[0] if outer else None
                image = inner.get_children()[0] if inner else None
                if image is not None:
                    game_id = getattr(image, "ewt_game_id", None)
                    if game_id:
                        return str(game_id)
        return getattr(self, "selected_game_id", None)

    def on_game_tile_button_press(self, tile: Any, event: Any, game_id: str) -> bool:
        """Select a tile on click; right-click opens the game's own menu."""
        flow = getattr(self, "home_flow", None)
        if flow is not None:
            child = tile.get_parent()
            if child is not None:
                flow.select_child(child)
        self._update_game_bar(game_id)
        button = self._event_button(event)
        if button == 3:
            self._game_context_menu(game_id, event)
            return True
        if button == 1 and event.type == self.Gdk.EventType._2BUTTON_PRESS:
            self.launch_game_id(game_id)
            return True
        return False

    def on_launch_home(self, _widget: Any = None) -> None:
        game_id = self._selected_home_game_id()
        if game_id:
            self.launch_game_id(game_id)

    def on_edit_home(self, _widget: Any = None) -> None:
        game_id = self._selected_home_game_id()
        if game_id:
            self.edit_game_id(game_id)

    # -- Games ---------------------------------------------------------
    def _build_games_tab(self) -> None:
        Gtk = self.Gtk
        # Column 0 holds the stable game ID; keep it hidden so handlers never
        # confuse a display name with a lookup key.
        self.games_store, games_view = self.make_tree(
            ["ID", "Name", "Runner", "Prefix", "Target", "Source", "Status"],
            [str, str, str, str, str, str, str],
        )
        games_view.get_column(0).set_visible(False)
        games_view.connect("row-activated", lambda *_: self.on_launch_game(None))
        games_view.connect("button-press-event", self.on_games_button_press)
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(games_view)
        self.games_view = games_view

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.pack_start(
            self.button("Add", self.on_add_game, "Add a game record manually"),
            False, False, 0,
        )
        toolbar.pack_start(
            self.button("Edit selected", self.on_edit_game, HELP["edit_selected"]),
            False, False, 0,
        )
        toolbar.pack_start(
            self.button("Launch selected", self.on_launch_game, HELP["launch_selected"]),
            False, False, 0,
        )
        toolbar.pack_start(self.menu_button("Import games", [
            ("Import installed Steam games", self.on_import_steam, HELP["steam_import"]),
            ("Import owned Steam games...", self.on_import_steam_owned, HELP["steam_owned_import"]),
            ("Scan folder...", self.on_scan_folder, HELP["scan_folder"]),
            ("Import ROMs...", self.on_import_roms, HELP["rom_import"]),
            ("Import APKs...", self.on_import_apks, HELP["apk_import"]),
            ("Import launcher games", self.on_import_launchers, HELP["launcher_import"]),
            ("Import Minecraft", self.on_import_minecraft, HELP["minecraft_import"]),
        ], HELP["game_import"]), False, False, 0)
        toolbar.pack_start(
            self.button("Detect Minecraft", self.on_detect_minecraft, HELP["minecraft_detection"]),
            False, False, 0,
        )
        toolbar.pack_start(
            self.button("Create desktop entry", self.on_desktop_entry, HELP["desktop_entry"]),
            False, False, 0,
        )
        toolbar.pack_start(
            self.button("Create desktop entries", self.on_desktop_entries_all, HELP["desktop_entries_all"]),
            False, False, 0,
        )
        toolbar.pack_start(
            self.button("Remove selected", self.on_remove_game, "Remove the selected game record"),
            False, False, 0,
        )
        box.pack_start(toolbar, False, False, 0)
        box.pack_start(
            self.hint(
                "Imports add metadata only and never install or download games. "
                "The Status column marks owned Steam games that are not installed locally."
            ),
            False, False, 0,
        )
        self.games_installed_filter = Gtk.CheckButton(label="Show only installed")
        self.games_installed_filter.set_active(True)
        self.games_installed_filter.set_tooltip_text(HELP["installed_filter"])
        self.games_installed_filter.connect("toggled", self.on_game_installed_filter_changed)
        box.pack_start(self.games_installed_filter, False, False, 0)
        box.pack_start(scrolled, True, True, 0)
        self.games_tab = box
        self._add_page("games", box)

    def refresh_games(self) -> None:
        self.games_store.clear()
        installed_only = self.games_installed_filter.get_active()
        text = getattr(self, "_search_text", lambda: "")()
        matches = getattr(self, "_game_matches_search", lambda game, value: True)
        for game in self.ctx.store.games().values():
            if not is_library_game(game):
                continue
            if installed_only and not is_game_installed(game):
                continue
            if not matches(game, text):
                continue
            runner = next((r for r in self.ctx.runners if r.id == game.get("runner_id")), None)
            self.games_store.append(game_row(game, runner))

    def on_game_installed_filter_changed(self, widget: Any = None) -> None:
        """Keep Home, Games and the header filter together."""
        if getattr(self, "_syncing_installed_filter", False):
            return
        active = bool(widget.get_active()) if widget is not None else True
        self._syncing_installed_filter = True
        try:
            checkboxes = [self.home_installed_filter, self.games_installed_filter]
            header_item = getattr(self, "header_installed_item", None)
            if header_item is not None:
                checkboxes.append(header_item)
            for checkbox in checkboxes:
                if checkbox.get_active() != active:
                    checkbox.set_active(active)
        finally:
            self._syncing_installed_filter = False
        self.refresh_home()
        self.refresh_games()

    def open_games_tab(self, _widget: Any = None) -> None:
        """Jump to the Games page, where all library imports now live."""
        self.select_page("games")

    # -- Dependencies ---------------------------------------------------
    def _build_dependencies_tab(self) -> None:
        Gtk = self.Gtk
        self.dependencies: list[SteamDependency] = []
        self.dependencies_store, dependencies_view = self.make_tree(
            ["Key", "App ID", "Name", "Type", "Status", "Install path"],
            [str, str, str, str, str, str],
        )
        dependencies_view.get_column(0).set_visible(False)
        dependencies_view.connect("row-activated", lambda *_: self.on_dependency_info(None))
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(dependencies_view)
        self.dependencies_view = dependencies_view

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Refresh dependencies", self.on_refresh_dependencies, HELP["refresh_dependencies"]),
            ("Dependency details", self.on_dependency_info, "Show read-only details for the selected dependency"),
        ):
            toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        box.pack_start(self.hint(HELP["steam_dependencies"]), False, False, 0)
        box.pack_start(scrolled, True, True, 0)
        self._add_page("dependencies", box)

    def refresh_dependencies(self) -> None:
        def task() -> list[SteamDependency]:
            return discover_steam_dependencies()

        def done(entries: list[SteamDependency] | None) -> None:
            self.dependencies = entries or []
            self.dependencies_store.clear()
            for entry in self.dependencies:
                self.dependencies_store.append([
                    f"{entry.appid}|{entry.path}", entry.appid, entry.name,
                    entry.kind, entry.status, str(entry.path),
                ])

        self.async_task(task, done)

    def on_refresh_dependencies(self, _widget: Any = None) -> None:
        self.log("Steam dependency scan complete")
        self.refresh_dependencies()

    def _selected_dependency(self) -> SteamDependency | None:
        row = self.selected(self.dependencies_view)
        if not row:
            return None
        key = str(row[0])
        return next(
            (entry for entry in self.dependencies if f"{entry.appid}|{entry.path}" == key),
            None,
        )

    def on_dependency_info(self, _widget: Any = None) -> None:
        entry = self._selected_dependency()
        if not entry:
            return
        self.show_info("\n".join([
            f"Name: {entry.name}",
            f"App ID: {entry.appid}",
            f"Type: {entry.kind}",
            f"Status: {entry.status}",
            f"Install path: {entry.path}",
            "",
            "Read-only dependency metadata. It is not a game and cannot be launched here.",
        ]))

    def _game_dialog(self, game: dict[str, Any] | None = None) -> Any:
        Gtk = self.Gtk
        config = game_config_values(game)
        dialog = Gtk.Dialog(
            title="Edit game" if game else "Add game", transient_for=self.window, modal=True,
        )
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        dialog.get_content_area().add(grid)
        rows: dict[str, tuple[Any, Any]] = {}
        row = 0

        def labeled(target: Any, key: str, label: str, widget: Any, start: int) -> int:
            label_widget = Gtk.Label(label=label, xalign=1.0)
            help_text = GAME_FIELD_HELP.get(key)
            if help_text:
                label_widget.set_tooltip_text(help_text)
                widget.set_tooltip_text(help_text)
            target.attach(label_widget, 0, start, 1, 1)
            target.attach(widget, 1, start, 1, 1)
            rows[key] = (label_widget, widget)
            return start + 1

        def configuration_row(key: str, label: str, widget: Any) -> None:
            nonlocal config_row
            config_row = labeled(config_grid, key, label, widget, config_row)

        name = Gtk.Entry(text=game["name"] if game else "")
        row = labeled(grid, "name", "Name", name, row)
        current_kind = "apk" if game and game.get("apk") else "rom" if game and game.get("rom") else "exe"
        kind = self.choice_combo(
            [
                ("exe", "Windows executable"),
                ("rom", "RetroArch ROM"),
                ("apk", "Android APK (Waydroid/Lepton)"),
            ],
            current_kind,
        )
        row = labeled(grid, "kind", "Type", kind, row)

        path_button = Gtk.FileChooserButton(title="Select file", action=Gtk.FileChooserAction.OPEN)
        file_filter = Gtk.FileFilter()
        file_filter.add_pattern("*")
        path_button.set_filter(file_filter)
        if game:
            current = game.get("exe") or game.get("rom") or game.get("apk")
            if current:
                path_button.set_filename(current)
        row = labeled(grid, "path", "File", path_button, row)
        runner = self.choice_combo(self.runner_options(), game.get("runner_id") if game else None)
        row = labeled(grid, "runner_id", "Runner", runner, row)
        args = Gtk.Entry(text=game.get("args", "") if game else "")
        row = labeled(grid, "args", "Arguments", args, row)
        workdir = Gtk.FileChooserButton(title="Working directory", action=Gtk.FileChooserAction.SELECT_FOLDER)
        if game and game.get("workdir"):
            workdir.set_filename(game["workdir"])
        row = labeled(grid, "workdir", "Working dir", workdir, row)
        core = self.choice_combo(
            [("", "(auto)")] + [
                (c["id"], f"{c['name']} - {c['system']}")
                for r in self.ctx.runners if r.type == "retroarch" for c in r.cores
            ],
            game.get("core_id") if game else None,
        )
        row = labeled(grid, "core_id", "RetroArch core", core, row)

        advanced = Gtk.Expander(label="More per-game settings")
        config_grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_min_content_width(520)
        scrolled.set_min_content_height(260)
        scrolled.add(config_grid)
        advanced_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        advanced_box.pack_start(
            self.hint(
                "Only fields relevant to the selected runner and handoff are shown. "
                "Hidden fields keep their stored values."
            ),
            False, False, 0,
        )
        advanced_box.pack_start(scrolled, True, True, 0)
        advanced.add(advanced_box)
        dialog.get_content_area().pack_start(advanced, True, True, 0)
        config_row = 0
        wrapper_options = [
            ("default", "Use global setting"),
            ("on", "Always on"),
            ("off", "Never"),
        ]

        prefix_options = [("", "(none)")] + [
            (item["id"], item["name"]) for item in self.ctx.store.prefixes().values()
        ]
        if config["prefix_id"] and not any(
            value == config["prefix_id"] for value, _ in prefix_options
        ):
            prefix_options.append((config["prefix_id"], f"{config['prefix_id']} (missing)"))
        prefix = self.choice_combo(prefix_options, config["prefix_id"])
        configuration_row("prefix_id", "Prefix", prefix)

        steam_appid = Gtk.Entry(text=config["steam_appid"])
        configuration_row("steam_appid", "Steam app ID", steam_appid)
        via_steam = Gtk.CheckButton(label="Launch through the Steam client")
        via_steam.set_active(config["launch_via_steam"])
        configuration_row("launch_via_steam", "Steam handoff", via_steam)
        protontricks = Gtk.CheckButton(label="Launch with Protontricks")
        protontricks.set_active(config["protontricks"])
        protontricks.set_tooltip_text(HELP["protontricks"])
        configuration_row("protontricks", "Protontricks", protontricks)
        protontricks_verbs = Gtk.Entry()
        protontricks_verbs.set_placeholder_text("d3dx9 vcrun2022")
        protontricks_verbs.set_width_chars(28)
        apply_verbs_button = self.button(
            "Apply verbs",
            lambda *_: self._apply_protontricks_verbs_from_editor(
                preview_game(), protontricks_verbs.get_text(),
            ),
            HELP["protontricks_verbs"],
        )
        verbs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        verbs_box.pack_start(protontricks_verbs, True, True, 0)
        verbs_box.pack_start(apply_verbs_button, False, False, 0)
        configuration_row("protontricks_verbs", "Protontricks verbs", verbs_box)
        launch_command = Gtk.Entry(text=config["launch_command"])
        configuration_row("launch_command", "Launch command", launch_command)

        gamemode = self.choice_combo(wrapper_options, config["wrapper_gamemode"])
        configuration_row("wrapper_gamemode", "GameMode", gamemode)
        mangohud = self.choice_combo(wrapper_options, config["wrapper_mangohud"])
        configuration_row("wrapper_mangohud", "MangoHud", mangohud)
        gamescope = self.choice_combo(wrapper_options, config["wrapper_gamescope"])
        configuration_row("wrapper_gamescope", "Gamescope", gamescope)
        gamescope_args = Gtk.Entry(text=config["gamescope_args"])
        configuration_row("gamescope_args", "Gamescope args", gamescope_args)

        waydroid_package = Gtk.Entry(text=config["waydroid_package"])
        configuration_row("waydroid_package", "Waydroid package", waydroid_package)
        lepton_context = Gtk.Entry(text=config["lepton_context"])
        configuration_row("lepton_context", "Lepton context", lepton_context)
        umu_gameid = Gtk.Entry(text=config["umu_gameid"])
        configuration_row("umu_gameid", "UMU game ID", umu_gameid)

        env_view = Gtk.TextView()
        env_view.set_size_request(-1, 90)
        env_view.get_buffer().set_text(config["env"])
        configuration_row("env", "Environment\n(KEY=value per line)", env_view)
        cover = Gtk.Entry(text=config["cover"])
        configuration_row("cover", "Cover image", cover)
        source = Gtk.Entry(text=config["source"])
        configuration_row("source", "Source", source)
        notes = Gtk.Entry(text=config["notes"])
        configuration_row("notes", "Notes", notes)
        controller_backend_options = [
            ("default", "Not specified"),
            ("steam-input", "Steam Input"),
            ("gamescope", "Gamescope"),
            ("manual", "Manual notes"),
        ]
        controller_profile = Gtk.Entry(text=config["controller_profile"])
        controller_profile.set_placeholder_text("Steam Input profile name/id")
        controller_backend = self.choice_combo(
            controller_backend_options, config["controller_backend"],
        )
        controller_notes = Gtk.Entry(text=config["controller_notes"])
        controller_notes.set_placeholder_text("Setup notes (not executed)")
        controller_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        controller_box.pack_start(controller_profile, False, False, 0)
        controller_box.pack_start(controller_backend, False, False, 0)
        controller_box.pack_start(controller_notes, False, False, 0)
        controller_box.set_tooltip_text(HELP["controller"])
        configuration_row("controller", "Controller profile", controller_box)

        def current_runner_type() -> str | None:
            runner_id = runner.get_active_id()
            return next(
                (item.type for item in self.ctx.runners if item.id == runner_id), None,
            )

        def preview_game() -> dict[str, Any]:
            return dict(game or {}, **{
                "runner_id": runner.get_active_id(),
                "source": source.get_text(),
                "exe": path_button.get_filename() or (game.get("exe") if game else None),
                "rom": game.get("rom") if game else None,
                "apk": game.get("apk") if game else None,
                "launch_command": launch_command.get_text(),
                "steam_appid": steam_appid.get_text(),
                "launch_via_steam": via_steam.get_active(),
                "use_protontricks": protontricks.get_active(),
            })

        def apply_visibility(*_args: Any) -> None:
            visible = relevant_game_fields(preview_game(), current_runner_type())
            for key, (label_widget, widget) in rows.items():
                show = key in visible
                label_widget.set_visible(show)
                widget.set_visible(show)

        for widget in (runner, kind, steam_appid, via_steam, protontricks):
            signal = "changed" if isinstance(
                widget, (self.Gtk.ComboBoxText, self.Gtk.Entry)
            ) else "toggled"
            widget.connect(signal, apply_visibility)

        dialog.show_all()
        apply_visibility()
        result = dialog.run()
        env_buffer = env_view.get_buffer()
        env_text = env_buffer.get_text(env_buffer.get_start_iter(), env_buffer.get_end_iter(), True)
        values = {
            "name": name.get_text().strip(),
            "path": path_button.get_filename(),
            "runner_id": runner.get_active_id(),
            "args": args.get_text(),
            "workdir": workdir.get_filename() or "",
            "core_id": core.get_active_id() or None,
            "kind": kind.get_active_id() or "exe",
            "prefix_id": prefix.get_active_id() or None,
            "steam_appid": steam_appid.get_text(),
            "launch_via_steam": via_steam.get_active(),
            "protontricks": protontricks.get_active(),
            "launch_command": launch_command.get_text(),
            "wrapper_gamemode": gamemode.get_active_id() or "default",
            "wrapper_gamescope": gamescope.get_active_id() or "default",
            "wrapper_mangohud": mangohud.get_active_id() or "default",
            "gamescope_args": gamescope_args.get_text(),
            "waydroid_package": waydroid_package.get_text(),
            "lepton_context": lepton_context.get_text(),
            "umu_gameid": umu_gameid.get_text(),
            "env": env_text,
            "cover": cover.get_text(),
            "source": source.get_text(),
            "notes": notes.get_text(),
            "controller_profile": controller_profile.get_text(),
            "controller_backend": controller_backend.get_active_id() or "default",
            "controller_notes": controller_notes.get_text(),
        }
        dialog.destroy()
        return result, values

    def _save_game(self, values: dict[str, Any], game: dict[str, Any] | None = None) -> None:
        if not values["name"]:
            raise EWTError("Name is required")
        changes = build_game_changes(values, game)
        if changes["launch_via_steam"] and not changes["steam_appid"]:
            raise EWTError("A Steam app ID is required to launch through Steam")
        if changes["use_protontricks"]:
            if not changes["steam_appid"]:
                raise EWTError("A Steam app ID is required for Protontricks")
            if changes["launch_via_steam"] or changes["launch_command"]:
                raise EWTError("Protontricks cannot be combined with Steam or launcher handoff")
            runner = next(
                (r for r in self.ctx.runners if r.id == values["runner_id"]), None,
            )
            if not runner or runner.type not in PROTON_TYPES:
                raise EWTError("Protontricks requires a Proton runner")

        if values["path"]:
            kind = values.get("kind", "exe")
            if Path(values["path"]).suffix.lower() == ".apk":
                kind = "apk"
            field = {"exe": "exe", "rom": "rom", "apk": "apk"}[kind]
            changes.update({key: None for key in ("exe", "rom", "apk") if key != field})
            changes[field] = values["path"]
        elif game:
            # Handoff entries can be targetless; keep any existing metadata intact.
            changes.update({key: game.get(key) for key in ("exe", "rom", "apk")})
        elif not changes["launch_command"] and not changes["steam_appid"]:
            raise EWTError("Name and file are required")

        changes.update({
            "name": values["name"],
            "runner_id": values["runner_id"],
            "args": values["args"],
            "workdir": values["workdir"],
            "core_id": values["core_id"],
        })
        if game:
            self.ctx.store.update_game(game["id"], changes)
            self.log(f"Updated game {game['name']}")
        else:
            self.ctx.store.add_game(make_game(**changes))
            self.log(f"Added game {values['name']}")
        self.refresh_games()

    def on_add_game(self, _widget: Any = None) -> None:
        result, values = self._game_dialog()
        if result == self.Gtk.ResponseType.OK:
            try:
                self._save_game(values)
            except EWTError as exc:
                self.show_error(exc)

    def on_edit_game(self, _widget: Any = None) -> None:
        row = self.selected(self.games_view)
        if row:
            self.edit_game_id(str(row[0]))

    def edit_game_id(self, game_id: str) -> None:
        game = self.ctx.store.get_game(game_id)
        if not game:
            return
        result, values = self._game_dialog(game)
        if result == self.Gtk.ResponseType.OK:
            try:
                self._save_game(values, game)
            except EWTError as exc:
                self.show_error(exc)

    def on_remove_game(self, _widget: Any = None) -> None:
        row = self.selected(self.games_view)
        if not row:
            return
        game = self.ctx.store.get_game(row[0])
        name = game["name"] if game else row[0]
        self.ctx.store.remove_game(row[0])
        self.log(f"Removed game {name}")
        self.refresh_games()

    def on_launch_game(self, _widget: Any = None) -> None:
        row = self.selected(self.games_view)
        if row:
            self.launch_game_id(str(row[0]))

    def on_games_button_press(self, view: Any, event: Any) -> bool:
        """Right-click a list row for the same menu used by cover tiles."""
        if self._event_button(event) != 3:
            return False
        hit = view.get_path_at_pos(int(event.x), int(event.y))
        if not hit:
            return False
        path = hit[0] if isinstance(hit, tuple) else hit
        view.set_cursor(path, None, False)
        row = self.selected(view)
        if not row:
            return False
        game_id = str(row[0])
        self._update_game_bar(game_id)
        self._game_context_menu(game_id, event)
        return True

    def launch_game_id(self, game_id: str) -> None:
        game = self.ctx.store.get_game(game_id)
        if not game:
            return
        if not is_game_installed(game):
            self.show_error(
                f"{game['name']} is not installed. Install it in Steam, then refresh "
                "the Steam library metadata."
            )
            return
        runner = next((r for r in self.ctx.runners if r.id == game.get("runner_id")), None)
        if not runner:
            self.show_error("No runner configured for this game")
            return
        if not runner.installed:
            self.show_error(f"Runner {runner.name} {runner.version} is not installed")
            return
        prefix = self.ctx.store.get_prefix(game["prefix_id"]) if game.get("prefix_id") else None
        # Launcher handoffs own their Wine/Proton prefix; do not create a stray
        # EloWineTool prefix just to satisfy a Wine runner choice.
        if (
            runner.type in PREFIX_TYPES | {"lepton"}
            and not prefix
            and not game.get("launch_command")
            and not game.get("launch_via_steam")
        ):
            prefix = ensure_game_prefix(game, self.ctx.store, self.ctx.settings, self.ctx.runners)

        def task() -> None:
            argv, env, cwd = build_game_command(game, runner, prefix, self.ctx.settings, self.ctx.tools)
            self.log("Launch: " + describe_command(argv, env))
            launch(game, runner, prefix, self.ctx.settings, self.ctx.paths, self.ctx.tools, wait=False, log_callback=self.log)

        self.async_task(task)
        self.ctx.store.update_game(game["id"], {"last_launched": now_iso()})

    def _apply_protontricks_verbs_from_editor(self, game: dict[str, Any], text: str) -> None:
        """Apply verbs entered in the game editor for a Steam Proton game."""
        runner = next((r for r in self.ctx.runners if r.id == game.get("runner_id")), None)
        if not runner or runner.type not in PROTON_TYPES:
            self.show_error("Protontricks verbs are only available for Proton games")
            return
        if not str(game.get("steam_appid") or "").strip():
            self.show_error("A Steam app ID is required for Protontricks verbs")
            return
        try:
            verbs = normalize_verbs([text])
            preview = describe_protontricks_verbs(game, verbs, self.ctx.tools)
        except EWTError as exc:
            self.show_error(exc)
            return
        if not self.confirm_changes(preview):
            return

        def task() -> None:
            try:
                proc = apply_protontricks_verbs(game, verbs, self.ctx.tools, log=self.log)
                detail = (proc.stdout or "") + (proc.stderr or "")
                self.GLib.idle_add(
                    self.log,
                    detail.strip() or f"Protontricks finished (status {proc.returncode})",
                )
                if proc.returncode != 0:
                    self.GLib.idle_add(
                        self.show_error, f"Protontricks exited with status {proc.returncode}",
                    )
            except EWTError as exc:
                self.GLib.idle_add(self.show_error, str(exc))

        self.async_task(task)

    def _create_desktop_entries(self, games: list[dict[str, Any]]) -> None:
        try:
            plan = build_desktop_entry_plan(games, self.ctx.paths)
            preview = describe_desktop_entry_plan(plan)
            if not any(item.action in WRITE_ACTIONS for item in plan):
                self.log("No desktop entries need to be created or refreshed")
                return
            if not self.confirm_changes(preview):
                return
            created = apply_desktop_entry_plan(plan)
        except EWTError as exc:
            self.show_error(exc)
            return
        for path in created:
            self.log(f"Desktop entry: {path}")

    def on_desktop_entry(self, _widget: Any = None) -> None:
        row = self.selected(self.games_view)
        if not row:
            return
        game = self.ctx.store.get_game(row[0])
        if game:
            self._create_desktop_entries([game])

    def on_desktop_entries_all(self, _widget: Any = None) -> None:
        self._create_desktop_entries([
            game for game in self.ctx.store.games().values()
            if is_library_game(game)
        ])

    def on_import_steam(self, _widget: Any = None) -> None:
        def task() -> None:
            created, updated = import_steam(self.ctx.store, self.ctx.settings, self.ctx.runners)
            self.log(f"Steam import: {created} new, {updated} updated")
            self.GLib.idle_add(self.refresh_games)
            self.GLib.idle_add(self.refresh_home)
            self.GLib.idle_add(self.refresh_dependencies)

        self.async_task(task)

    def on_import_steam_owned(self, _widget: Any = None) -> None:
        """Prompt for a browser-obtained Steam key and preview owned games."""
        Gtk = self.Gtk
        dialog = Gtk.Dialog(
            title="Import owned Steam games", transient_for=self.window, modal=True,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        dialog.get_content_area().add(grid)
        note = Gtk.Label(
            label=(
                "Creates inert metadata records for owned Steam games that are "
                "not installed. The key is not saved or shown in logs."
            ),
            wrap=True,
        )
        note.set_line_wrap(True)
        grid.attach(note, 0, 0, 2, 1)
        grid.attach(self.hint(HELP["steam_id64"]), 0, 1, 2, 1)
        grid.attach(Gtk.Label(label="SteamID64", xalign=1.0), 0, 2, 1, 1)
        steam_entry = Gtk.Entry(text=detect_steam_id() or "")
        steam_entry.set_tooltip_text(HELP["steam_id64"])
        grid.attach(steam_entry, 1, 2, 1, 1)
        grid.attach(self.hint(HELP["api_key"]), 0, 3, 2, 1)
        grid.attach(Gtk.Label(label="Web API key", xalign=1.0), 0, 4, 1, 1)
        key_entry = Gtk.Entry()
        key_entry.set_visibility(False)
        key_entry.set_tooltip_text(HELP["api_key"])
        grid.attach(key_entry, 1, 4, 1, 1)
        grid.attach(
            Gtk.LinkButton(uri=API_KEY_URL, label="Open Steam Web API key page"),
            0, 5, 2, 1,
        )
        dialog.show_all()
        result = dialog.run()
        steam_id = steam_entry.get_text().strip()
        api_key = key_entry.get_text().strip()
        dialog.destroy()
        if result != Gtk.ResponseType.OK:
            return
        if not steam_id:
            self.show_error("Enter your SteamID64 or log into Steam first.")
            return
        if not api_key:
            self.show_error(f"Paste a Web API key from {API_KEY_URL}.")
            return

        def task() -> list[Any]:
            return fetch_owned_games(api_key, steam_id)

        def done(owned: list[Any] | None) -> None:
            if owned is None:
                return
            plan = build_owned_plan(self.ctx.store, owned, self.ctx.runners)
            preview = format_owned_plan(plan, len(owned))
            confirm = Gtk.MessageDialog(
                transient_for=self.window, flags=0,
                message_type=Gtk.MessageType.QUESTION,
                buttons=Gtk.ButtonsType.OK_CANCEL,
                text=preview + "\n\nSave these metadata records?",
            )
            response = confirm.run()
            confirm.destroy()
            if response != Gtk.ResponseType.OK:
                self.log("Steam owned-metadata import cancelled")
                return
            created, updated = apply_owned_plan(self.ctx.store, plan)
            self.log(f"Steam owned metadata: {created} added, {updated} updated")
            self.refresh_home()
            self.refresh_games()
            self.refresh_dependencies()

        self.async_task(task, done)

    def _directory_dialog(self, title: str) -> str | None:
        dialog = self.Gtk.FileChooserDialog(
            title=title, transient_for=self.window, action=self.Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(self.Gtk.STOCK_CANCEL, self.Gtk.ResponseType.CANCEL, self.Gtk.STOCK_OPEN, self.Gtk.ResponseType.OK)
        result = dialog.run()
        path = dialog.get_filename()
        dialog.destroy()
        return path if result == self.Gtk.ResponseType.OK else None

    def on_scan_folder(self, _widget: Any = None) -> None:
        path = self._directory_dialog("Scan folder for Windows games")
        if not path:
            return

        def task() -> None:
            count = scan_for_games(path, self.ctx.store, self.ctx.settings, self.ctx.runners)
            self.log(f"Added {count} games from {path}")
            self.GLib.idle_add(self.refresh_games)

        self.async_task(task)

    def on_import_roms(self, _widget: Any = None) -> None:
        path = self._directory_dialog("Import ROMs from folder")
        if not path:
            return

        def task() -> None:
            count = import_roms(self.ctx.store, self.ctx.settings, self.ctx.runners, [path], strict=True)
            self.log(f"Added {count} ROMs")
            self.GLib.idle_add(self.refresh_games)

        self.async_task(task)

    def on_import_apks(self, _widget: Any = None) -> None:
        path = self._directory_dialog("Import Android APKs from folder")
        if not path:
            return

        def task() -> None:
            count = import_apks(self.ctx.store, self.ctx.settings, self.ctx.runners, [path], strict=True)
            self.log(f"Added {count} Android games")
            self.GLib.idle_add(self.refresh_games)

        self.async_task(task)

    def on_import_launchers(self, _widget: Any = None) -> None:
        def task() -> None:
            counts = import_launchers(self.ctx.store, self.ctx.runners)
            detail = ", ".join(f"{name}={count}" for name, count in counts.items())
            self.log(f"Launcher import: {sum(counts.values())} game(s). {detail}")
            self.GLib.idle_add(self.refresh_games)

        self.async_task(task)

    def on_import_minecraft(self, _widget: Any = None) -> None:
        def task() -> None:
            created, updated = import_minecraft(self.ctx.store, self.ctx.settings, self.ctx.runners)
            self.log(f"Minecraft import: {created} new, {updated} updated")
            self.GLib.idle_add(self.refresh_games)

        self.async_task(task)

    def on_detect_minecraft(self, _widget: Any = None) -> None:
        def finish(entries: Any) -> None:
            if entries is None:
                return
            text = format_table(
                ["ID", "EDITION", "VERSION", "SOURCE", "RUNNER", "PATH"],
                [
                    (entry.id, entry.edition, entry.version or "-", entry.source,
                     entry.runner_id or "-", str(entry.path))
                    for entry in entries
                ],
            )
            self.show_info(text or "No Minecraft installations detected")
            self.log(f"Minecraft detection: {len(entries)} read-only result(s); no library records added")

        self.async_task(
            lambda: detect_minecraft(self.ctx.settings, self.ctx.runners),
            finish,
        )

    # -- Launchers -----------------------------------------------------
    def _build_launchers_tab(self) -> None:
        Gtk = self.Gtk
        self.launchers: list[Any] = []
        self.launchers_store, launchers_view = self.make_tree(
            ["ID", "Name", "Kind", "Source", "Mode", "Version", "Command", "Path"],
            [str, str, str, str, str, str, str, str],
        )
        launchers_view.get_column(0).set_visible(False)
        launchers_view.connect("row-activated", lambda *_: self.on_launch_launcher(None))
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(launchers_view)
        self.launchers_view = launchers_view

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Refresh launchers", self.on_refresh_launchers, HELP["refresh_launchers"]),
            ("Launch launcher", self.on_launch_launcher, "Launch the selected launcher app when it is launchable"),
            ("Launcher details", self.on_launcher_info, "Show details for the selected launcher app"),
            ("Import games from launcher", self.on_import_launcher_games, HELP["launcher_import_one"]),
        ):
            toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        box.pack_start(self.hint(HELP["launcher_scope"]), False, False, 0)
        box.pack_start(scrolled, True, True, 0)
        self._add_page("launchers", box)

    def refresh_launchers(self) -> None:
        self.launchers = detect_launchers(self.ctx.tools)
        self.launchers_store.clear()
        for launcher in self.launchers:
            self.launchers_store.append([
                launcher.id, launcher.name, launcher.kind, launcher.source,
                "Metadata only" if launcher.metadata_only else "Launchable",
                launcher.version or "-", launcher.command_text, str(launcher.path or "-"),
            ])

    def _selected_launcher(self) -> Any | None:
        row = self.selected(self.launchers_view)
        if not row:
            return None
        return next((item for item in self.launchers if item.id == row[0]), None)

    def on_refresh_launchers(self, _widget: Any = None) -> None:
        def task() -> None:
            self.ctx._tools = None
            self.log("Launcher scan complete")
            self.GLib.idle_add(self.refresh_launchers)

        self.async_task(task)

    def on_launch_launcher(self, _widget: Any = None) -> None:
        launcher = self._selected_launcher()
        if not launcher:
            return
        if launcher.metadata_only:
            self.show_info(f"{launcher.name} is metadata only; it cannot be launched here.")
            return
        self.log("Launch: " + launcher.command_text)

        def task() -> None:
            proc = launch_launcher(launcher)
            if proc:
                self.log(f"Launched {launcher.name} (PID {proc.pid})")

        self.async_task(task)

    def on_launcher_info(self, _widget: Any = None) -> None:
        launcher = self._selected_launcher()
        if not launcher:
            return
        self.show_info("\n".join([
            f"Name: {launcher.name} ({launcher.id})",
            f"Kind: {launcher.kind}  Source: {launcher.source}",
            f"Mode: {'Metadata only' if launcher.metadata_only else 'Launchable'}",
            f"Version: {launcher.version or '-'}",
            f"Command: {launcher.command_text}",
            f"Path: {launcher.path or '-'}",
            "",
            launcher.details,
        ]))

    def on_import_launcher_games(self, _widget: Any = None) -> None:
        launcher = self._selected_launcher()
        if not launcher:
            return
        source = launcher.id if launcher.id in LAUNCHERS else launcher.source
        if source not in LAUNCHERS:
            self.show_info(f"No game importer is available for {launcher.name}.")
            return

        def task() -> None:
            counts = import_launchers(self.ctx.store, self.ctx.runners, [source])
            self.log(f"Launcher import ({source}): {counts.get(source, 0)} game(s)")
            self.GLib.idle_add(self.refresh_games)

        self.async_task(task)

    # -- Runners -------------------------------------------------------
    def _build_runners_tab(self) -> None:
        Gtk = self.Gtk
        # Column 0 holds the stable runner ID so catalog versions with the
        # same name/type can still be selected unambiguously.
        self.runners_store, runners_view = self.make_tree(
            ["ID", "Type", "Name", "Version", "Status", "Enabled", "Path"],
            [str, str, str, str, str, str, str],
        )
        runners_view.get_column(0).set_visible(False)
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(runners_view)
        self.runners_view = runners_view
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Refresh discovery", self.on_refresh_runners, HELP["refresh_discovery"]),
            ("Enable / disable", self.on_toggle_runner, HELP["toggle_runner"]),
            ("Runner details", self.on_runner_info, HELP["runner_details"]),
            ("Check available", self.on_check_runner_availability, HELP["check_available"]),
        ):
            toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        filters = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.runners_installed_filter = Gtk.CheckButton(label="Show only installed")
        self.runners_recommended_filter = Gtk.CheckButton(label="Show only recommended")
        for checkbox in (self.runners_installed_filter, self.runners_recommended_filter):
            checkbox.set_tooltip_text(HELP["runner_filters"])
            checkbox.connect("toggled", self.on_runner_filter_changed)
            filters.pack_start(checkbox, False, False, 0)
        box.pack_start(filters, False, False, 0)
        box.pack_start(scrolled, True, True, 0)
        self._add_page("runners", box)

    def refresh_runners(self) -> None:
        runners = filter_runners(
            self.ctx.runners,
            installed_only=self.runners_installed_filter.get_active(),
            recommended_only=self.runners_recommended_filter.get_active(),
        )
        self.runners_store.clear()
        for runner in runners:
            self.runners_store.append([
                runner.id, runner.type_label, runner.name, runner.version,
                runner.status_label, "yes" if runner.enabled else "no", str(runner.binary),
            ])

    def on_runner_filter_changed(self, _widget: Any = None) -> None:
        self.refresh_runners()

    def on_refresh_runners(self, _widget: Any = None) -> None:
        def task() -> None:
            self.ctx._runners = self.ctx.discovery.scan()
            self.ctx._tools = None
            installed = sum(1 for runner in self.ctx.runners if runner.installed)
            uninstalled = len(self.ctx.runners) - installed
            self.log(f"Found {installed} installed runners; {uninstalled} catalog versions are uninstalled")
            self.GLib.idle_add(self.refresh_runners)
            self.GLib.idle_add(self.refresh_settings)

        self.async_task(task)

    def on_check_runner_availability(self, _widget: Any = None) -> None:
        """Read-only metadata check; never installs or updates anything."""

        def task() -> None:
            try:
                report, comparisons = check_installed(
                    self.ctx.discovery.collect_installed(),
                )
                self.GLib.idle_add(
                    self.show_info, describe_availability(report, comparisons),
                )
            except Exception as exc:  # noqa: BLE001 - show failures without crashing the UI
                self.GLib.idle_add(self.show_error, f"Availability check failed: {exc}")

        self.async_task(task)

    def on_toggle_runner(self, _widget: Any = None) -> None:
        row = self.selected(self.runners_view)
        if not row:
            return
        runner = next((r for r in self.ctx.runners if r.id == row[0]), None)
        if not runner:
            return
        if not runner.installed:
            self.show_error(f"{runner.name} {runner.version} is not installed")
            return
        disabled = set(self.ctx.settings.get("disabled_runners", []) or [])
        if runner.enabled:
            disabled.add(runner.id)
            runner.enabled = False
        else:
            disabled.discard(runner.id)
            runner.enabled = True
        self.ctx.settings.set("disabled_runners", sorted(disabled))
        self.ctx.settings.save()
        self.refresh_runners()

    def on_runner_info(self, _widget: Any = None) -> None:
        row = self.selected(self.runners_view)
        if not row:
            return
        runner = next((r for r in self.ctx.runners if r.id == row[0]), None)
        if runner:
            text = "\n".join(f"{key}: {value}" for key, value in runner.to_dict().items() if key != "cores")
            if runner.cores:
                text += f"\ncores: {', '.join(c['name'] for c in runner.cores)}"
            self.show_info(text)

    # -- Prefixes ------------------------------------------------------
    def _build_prefixes_tab(self) -> None:
        Gtk = self.Gtk
        self.prefixes_store, prefixes_view = self.make_tree(
            ["Name", "Arch", "Runner", "Path"], [str, str, str, str],
        )
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(prefixes_view)
        self.prefixes_view = prefixes_view
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Create", self.on_create_prefix, "Create a new EloWineTool-managed prefix record"),
            ("Delete", self.on_delete_prefix, "Delete the selected prefix record and its files"),
            ("Configure", self.on_prefix_config, "Edit stored Wine/Proton configuration fields"),
            ("winecfg", self.on_prefix_tool("winecfg"), "Run Wine's graphical configuration tool"),
            ("regedit", self.on_prefix_tool("regedit"), "Run Wine's registry editor"),
            ("Verb browser", self.on_prefix_verb_browser, HELP["verb_browser"]),
            ("Enter verbs", self.on_prefix_winetricks, HELP["quick_verbs"]),
            ("Repair (wineboot -u)", self.on_prefix_tool("repair"), HELP["repair"]),
            ("Run EXE", self.on_prefix_run_exe, HELP["run_exe"]),
            ("Create prefix shortcut", self.on_prefix_shortcut, HELP["prefix_shortcut"]),
        ):
            toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        page.pack_start(toolbar, False, False, 0)
        page.pack_start(self.hint(HELP["prefix_scope"]), False, False, 0)
        page.pack_start(scrolled, True, True, 0)

        # The prefix tab has live tools for programs, drives, backups,
        # templates and health; no roadmap slots remain.
        self.prefix_tools = Gtk.Notebook()
        self.prefix_tools.append_page(page, Gtk.Label(label="Prefixes"))
        self.prefix_tools.append_page(
            self._build_prefix_templates_panel(), Gtk.Label(label="Templates"),
        )
        self.prefix_tools.append_page(
            self._build_prefix_health_panel(), Gtk.Label(label="Health"),
        )
        self.prefix_tools.append_page(
            self._build_prefix_programs_panel(), Gtk.Label(label="Programs"),
        )
        self.prefix_tools.append_page(
            self._build_prefix_drives_panel(), Gtk.Label(label="Drives"),
        )
        self.prefix_tools.append_page(
            self._build_prefix_backup_panel(), Gtk.Label(label="Backup"),
        )
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.pack_start(self.prefix_tools, True, True, 0)
        self._add_page("prefixes", outer)

    def _build_prefix_templates_panel(self) -> Any:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Prefix templates and clone</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(
            self.hint(
                "Templates store EloWineTool-managed prefix settings. "
                "Lutris/Steam-owned prefixes are never cloned or modified. "
                + HELP["template_scope"]
            ),
            False, False, 0,
        )
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Save from prefix", self.on_template_save, "Save settings from the selected prefix"),
            ("Apply to prefix", self.on_template_apply, "Apply the selected template to the selected prefix"),
            ("Clone prefix", self.on_template_clone, "Create a new metadata-only copy of the selected prefix"),
            ("Delete template", self.on_template_delete, "Delete the selected template record"),
        ):
            toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)

        self.template_store, template_view = self.make_tree(
            ["ID", "Name", "Arch", "Runner", "Verbs"], [str, str, str, str, str],
        )
        template_view.get_column(0).set_visible(False)
        self.template_view = template_view
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(template_view)
        scrolled.set_min_content_height(150)
        box.pack_start(scrolled, True, True, 0)

        box.pack_start(
            self.hint(
                "Saved verb sets can be attached to templates or loaded in the "
                "verb browser. Selecting one here does not apply verbs."
            ),
            False, False, 0,
        )
        self.template_seed_store, seed_view = self.make_tree(
            ["Saved verb set", "Verbs"], [str, str],
        )
        seed_view.set_tooltip_text(HELP["saved_verbs"])
        seed_scrolled = Gtk.ScrolledWindow()
        seed_scrolled.add(seed_view)
        seed_scrolled.set_min_content_height(80)
        box.pack_start(seed_scrolled, True, True, 0)
        return box

    def _build_prefix_health_panel(self) -> Any:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Prefix health (read-only)</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(
            Gtk.Label(
                label="Select a prefix on the Prefixes page, then run checks. "
                "Nothing is installed, written or repaired by this report.",
                xalign=0.0,
            ),
            False, False, 0,
        )
        self.health_status = Gtk.Label(
            label="No prefix checked yet", xalign=0.0,
        )
        box.pack_start(self.health_status, False, False, 0)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        toolbar.pack_start(
            self.button("Run checks", self.on_prefix_health), False, False, 0,
        )
        box.pack_start(toolbar, False, False, 0)
        self.health_store, health_view = self.make_tree(
            ["Status", "Check", "Detail"], [str, str, str],
        )
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(health_view)
        scrolled.set_min_content_height(260)
        box.pack_start(scrolled, True, True, 0)
        return box

    def refresh_prefixes(self) -> None:
        self.prefixes_store.clear()
        for prefix in self.ctx.store.prefixes().values():
            runner = next((r for r in self.ctx.runners if r.id == prefix.get("runner_id")), None)
            self.prefixes_store.append([
                prefix["name"], prefix.get("arch", ""), runner.name if runner else prefix.get("runner_id") or "-",
                prefix["path"],
            ])
        self.template_store.clear()
        for item in self.ctx.store.templates().values():
            self.template_store.append([
                item["id"], item["name"], item.get("arch", ""),
                item.get("runner_id") or "-",
                " ".join(template_verbs(self.ctx.store, item)) or "-",
            ])
        self.template_seed_store.clear()
        for item in self.ctx.store.verb_sets().values():
            self.template_seed_store.append([item["name"], " ".join(item["verbs"])])

    def _selected_prefix(self) -> dict[str, Any] | None:
        row = self.selected(self.prefixes_view)
        if not row:
            return None
        return next((p for p in self.ctx.store.prefixes().values() if p["name"] == row[0] and p["path"] == row[3]), None)

    def _selected_template(self) -> dict[str, Any] | None:
        row = self.selected(self.template_view)
        if not row or not row[0]:
            return None
        return self.ctx.store.get_template(row[0])

    def on_template_save(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        Gtk = self.Gtk
        dialog = Gtk.Dialog(
            title=f"Save template from {prefix['name']}", transient_for=self.window, modal=True,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        dialog.get_content_area().add(grid)
        name = Gtk.Entry(text=f"{prefix['name']} template")
        saved = [("", "(none)")] + [
            (set_id, item["name"]) for set_id, item in self.ctx.store.verb_sets().items()
        ]
        verb_set = self.choice_combo(saved)
        verb_set.set_tooltip_text(HELP["template_verbs"])
        verbs = Gtk.Entry()
        verbs.set_placeholder_text("Extra verbs (space separated)")
        verbs.set_tooltip_text(HELP["template_verbs"])
        notes = Gtk.Entry()
        notes.set_tooltip_text(HELP["notes"])
        for index, (label, widget) in enumerate((
            ("Name", name), ("Verb set", verb_set), ("Extra verbs", verbs), ("Notes", notes),
        )):
            grid.attach(Gtk.Label(label=label, xalign=1.0), 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        dialog.show_all()
        result = dialog.run()
        values = (
            name.get_text().strip(), verb_set.get_active_id(),
            verbs.get_text(), notes.get_text(),
        )
        dialog.destroy()
        if result != Gtk.ResponseType.OK:
            return
        try:
            record = template_from_prefix(
                self.ctx.store, values[0], prefix,
                values[2].split(), values[1], values[3],
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.refresh_prefixes()
        self.log(f"Saved template {record['name']} ({record['id']})")

    def on_template_apply(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        template = self._selected_template()
        if not prefix or not template:
            self.show_error("Select a prefix on the Prefixes page and a template first")
            return
        verbs = template_verbs(self.ctx.store, template)
        tool = self.ctx.tools.get("winetricks") or "winetricks"
        preview = describe_template_apply(prefix, template, verbs, tool)
        message = (
            preview
            + "\n\nPrefix settings will be updated. Winetricks verbs are listed "
            "above but are NOT installed by this action."
        )
        if not self.confirm_action(f"Apply template {template['name']}", message):
            self.log("Template apply cancelled")
            return
        try:
            result = apply_template(self.ctx.store, prefix["id"], template["id"])
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.refresh_prefixes()
        self.log(f"Applied template {template['name']} to {prefix['name']}")
        if result["verbs"]:
            self.log(
                "Pending winetricks verbs: " + " ".join(result["verbs"])
                + " (use the Verb browser to install them)"
            )

    def on_template_clone(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        name = self._ask_text("Clone prefix", "New prefix name", f"{prefix['name']} copy")
        if not name:
            return
        detail = (
            f"Source: {prefix['name']} ({prefix['path']})\n"
            f"New: {name}\n\nOnly metadata is copied; no prefix files are duplicated."
        )
        if not self.confirm_action("Clone prefix", detail):
            return
        try:
            clone = clone_prefix(self.ctx.store, prefix["id"], name, self.ctx.settings)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.refresh_prefixes()
        self.log(f"Cloned {prefix['name']} into {clone['name']} at {clone['path']}")

    def on_template_delete(self, _widget: Any = None) -> None:
        template = self._selected_template()
        if not template:
            return
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window, flags=0, message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.YES_NO,
            text=f"Delete template {template['name']}?",
        )
        response = dialog.run()
        dialog.destroy()
        if response != self.Gtk.ResponseType.YES:
            return
        self.ctx.store.remove_template(template["id"])
        self.refresh_prefixes()
        self.log(f"Deleted template {template['name']}")

    def on_prefix_health(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            self.show_error("Select a prefix on the Prefixes page first")
            return
        self.health_status.set_text(f"Checking {prefix['name']} ...")

        def task() -> Any:
            return collect_health(prefix, self.ctx.runners, self.ctx.paths.desktop_dir)

        self.async_task(task, done=self._show_health_report)

    def _show_health_report(self, report: Any) -> None:
        if not report:
            self.health_status.set_text("Health check failed; see the log")
            return
        summary = report["summary"]
        self.health_status.set_text(
            f"{report['prefix_name']}: {summary['error']} error(s), "
            f"{summary['warning']} warning(s), {summary['info']} info, "
            f"{summary['ok']} ok"
        )
        self.health_store.clear()
        for check in report["checks"]:
            self.health_store.append([
                check["status"].upper(), check["label"], check["detail"],
            ])
        self.log(f"Health report ready for {report['prefix_name']}")

    # -- installed programs ---------------------------------------------
    def _build_prefix_programs_panel(self) -> Any:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Installed programs</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(
            Gtk.Label(
                label="Reads registry uninstall keys and Program Files folders inside "
                "the selected prefix. Scanning never changes the prefix.",
                xalign=0.0,
            ),
            False, False, 0,
        )
        self.programs_status = Gtk.Label(label="Select a prefix, then scan", xalign=0.0)
        box.pack_start(self.programs_status, False, False, 0)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, handler, tooltip in (
            ("Scan programs", self.on_prefix_programs_scan, "Scan the selected prefix for installed Windows programs"),
            ("Add as game", self.on_prefix_program_add, "Add the selected program to the Games library"),
            ("Create program shortcut", self.on_prefix_program_shortcut, HELP["program_shortcut"]),
        ):
            toolbar.pack_start(self.button(label, handler, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        self.program_store, view = self.make_tree(
            ["ID", "Name", "Version", "Source", "Location"], [str] * 5,
        )
        self.program_view = view
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(view)
        scrolled.set_min_content_height(240)
        box.pack_start(scrolled, True, True, 0)
        return box

    def _program_selection(self) -> dict[str, Any] | None:
        row = self.selected(self.program_view)
        if not row or not row[0]:
            return None
        return next(
            (item for item in getattr(self, "program_records", []) if item["id"] == row[0]),
            None,
        )

    def on_prefix_programs_scan(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            self.show_error("Select a prefix on the Prefixes page first")
            return
        self.programs_status.set_text(f"Scanning {prefix['name']} ...")

        def task() -> Any:
            return scan_programs(prefix)

        self.async_task(task, done=self._show_programs)

    def _show_programs(self, programs: Any) -> None:
        if programs is None:
            self.programs_status.set_text("Program scan failed; see the log")
            return
        self.program_records = programs
        self.program_store.clear()
        for item in programs:
            self.program_store.append([
                item["id"], item["name"], item.get("version", ""),
                item["source"], item.get("location", ""),
            ])
        self.programs_status.set_text(f"{len(programs)} program(s) detected")
        self.log("Program inventory scan complete")

    def on_prefix_program_add(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        program = self._program_selection()
        if not prefix or not program:
            self.show_error("Scan programs and select a program first")
            return
        try:
            game = program_game(program, prefix)
            if self.ctx.store.resolve_game(game["id"]):
                self.show_error(f"A game named {game['name']} already exists")
                return
            preview = (
                f"Add game {game['name']}\n  runner: {game.get('runner_id') or '-'}\n"
                f"  prefix: {game.get('prefix_id') or '-'}\n  exe: {game['exe']}"
            )
            if not self.confirm_changes(preview):
                return
            game_id = self.ctx.store.add_game(game)
        except (ValueError, EWTError) as exc:
            self.show_error(str(exc))
            return
        self.refresh_games()
        self.log(f"Added game {game['name']} ({game_id}) from the program inventory")

    def on_prefix_program_shortcut(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        program = self._program_selection()
        if not prefix or not program:
            self.show_error("Scan programs and select a program first")
            return
        candidates = program.get("exe_candidates") or []
        if not candidates:
            self.show_error("This program has no executable candidate")
            return
        runner_id = prefix.get("runner_id")
        runner = next((item for item in self.ctx.runners if item.id == runner_id), None)
        preview = f"Create desktop shortcut for {program['name']}\n  exe: {candidates[0]}"
        if not self.confirm_changes(preview):
            return
        try:
            path = create_shortcut(
                program["name"], candidates[0], "", prefix,
                runner.id if runner else None, self.ctx.paths,
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.log(f"Created shortcut: {path}")

    # -- drive mappings --------------------------------------------------
    def _build_prefix_drives_panel(self) -> Any:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Drive mappings</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(
            Gtk.Label(
                label="Inspect dosdevices symlinks. C: is reserved; external prefixes "
                "cannot be changed here.",
                xalign=0.0,
            ),
            False, False, 0,
        )
        self.drives_status = Gtk.Label(label="Select a prefix, then refresh", xalign=0.0)
        box.pack_start(self.drives_status, False, False, 0)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, handler, tooltip in (
            ("Refresh drives", self.on_prefix_drives_refresh, "Reread dosdevices mappings for the selected prefix"),
            ("Add drive", self.on_prefix_drive_add, "Map a drive letter to a directory; C: is reserved"),
            ("Remove drive", self.on_prefix_drive_remove, "Remove the selected drive mapping"),
        ):
            toolbar.pack_start(self.button(label, handler, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        self.drive_store, view = self.make_tree(
            ["Drive", "Target", "Status", "Resolved"], [str] * 4,
        )
        self.drive_view = view
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(view)
        scrolled.set_min_content_height(220)
        box.pack_start(scrolled, True, True, 0)
        return box

    def _refresh_drive_rows(self, prefix: dict[str, Any] | None = None) -> None:
        prefix = prefix or self._selected_prefix()
        if not prefix:
            self.drives_status.set_text("Select a prefix on the Prefixes page first")
            return
        try:
            drives = list_drives(prefix)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.drive_store.clear()
        for drive in drives:
            self.drive_store.append([
                f"{drive['letter']}:", drive["target"] or "-",
                "missing" if not drive["exists"] else "ok",
                drive["resolved"] or "-",
            ])
        self.drives_status.set_text(f"{prefix['name']}: {len(drives)} mapping(s)")

    def on_prefix_drives_refresh(self, _widget: Any = None) -> None:
        self._refresh_drive_rows()

    def on_prefix_drive_add(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            self.show_error("Select a prefix on the Prefixes page first")
            return
        letter = self._ask_text("Add drive", "Drive letter (D-Z):")
        if letter is None:
            return
        target = self._ask_file(f"Choose the target for {letter.upper()}:")
        if target is None:
            return
        try:
            proposal = propose_drive_add(prefix, letter, str(target))
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if not self.confirm_changes(describe_drive_change(proposal)):
            return
        try:
            apply_drive_change(proposal, log=self.log)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self._refresh_drive_rows(prefix)

    def on_prefix_drive_remove(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        row = self.selected(self.drive_view)
        if not prefix or not row or not row[0]:
            self.show_error("Select a drive mapping to remove")
            return
        try:
            proposal = propose_drive_remove(prefix, str(row[0]).rstrip(":"))
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if not self.confirm_changes(describe_drive_change(proposal)):
            return
        try:
            apply_drive_change(proposal, log=self.log)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self._refresh_drive_rows(prefix)

    # -- prefix backups --------------------------------------------------
    def _build_prefix_backup_panel(self) -> Any:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Prefix backup and restore</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(self.hint(HELP["backup"]), False, False, 0)
        self.backup_status = Gtk.Label(label="Select a prefix for export, or an archive for restore", xalign=0.0)
        box.pack_start(self.backup_status, False, False, 0)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, handler, tooltip in (
            ("Export metadata", self.on_prefix_backup_metadata, "Save prefix settings without prefix files"),
            ("Export with files", self.on_prefix_backup_files, "Save prefix settings and prefix files"),
            ("Restore archive", self.on_prefix_restore, "Restore a backup into a managed prefix"),
        ):
            toolbar.pack_start(self.button(label, handler, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        return box

    def _export_prefix_backup(self, include_files: bool) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            self.show_error("Select a prefix on the Prefixes page first")
            return
        target = self._ask_file("Choose the backup archive path", save=True)
        if target is None:
            return
        if target.suffix.lower() not in {".gz", ".tar"}:
            target = target.with_name(target.name + ".tar.gz")
        try:
            preview = describe_export(prefix, target, include_files)
            if not self.confirm_changes(preview):
                return
            result = export_prefix(
                prefix, target, include_files=include_files, log=self.log,
            )
            self.backup_status.set_text(f"Backed up to {result['path']}")
        except EWTError as exc:
            self.show_error(str(exc))

    def on_prefix_backup_metadata(self, _widget: Any = None) -> None:
        self._export_prefix_backup(False)

    def on_prefix_backup_files(self, _widget: Any = None) -> None:
        self._export_prefix_backup(True)

    def on_prefix_restore(self, _widget: Any = None) -> None:
        archive = self._ask_file("Choose a prefix backup archive")
        if archive is None:
            return
        try:
            info = read_archive(archive)
            target = self.ctx.store.get_prefix(str(info["marker"].get("prefix_id") or ""))
            if not target:
                needle = self._ask_text("Restore target", "Target prefix ID:")
                if needle is None:
                    return
                target = self.ctx.store.get_prefix(needle)
            if not target:
                raise EWTError("Unknown restore target prefix")
            if not self.confirm_changes(describe_restore(info, target)):
                return
            result = restore_prefix(info, target, self.ctx.store, log=self.log)
            self.backup_status.set_text(f"Restored {result['prefix']['name']}")
            self.refresh_prefixes()
        except EWTError as exc:
            self.show_error(str(exc))

    def _prefix_run_dialog(self, title: str, shortcut: bool) -> tuple[Any, str, str, str, str] | None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        dialog.get_content_area().add(grid)
        name = Gtk.Entry()
        file_button = Gtk.FileChooserButton(
            title="Select executable", action=Gtk.FileChooserAction.OPEN,
        )
        file_button.set_tooltip_text("Executable inside or reachable from the selected prefix")
        args = Gtk.Entry()
        args.set_placeholder_text("Arguments (optional)")
        args.set_tooltip_text("Arguments passed to the executable when it runs")
        runner = self.choice_combo(self.runner_options(PREFIX_TYPES))
        runner.set_tooltip_text(HELP["runner"])
        rows = [
            ("Executable", file_button, "Executable inside or reachable from the selected prefix"),
            ("Arguments", args, "Arguments passed to the executable when it runs"),
            ("Runner", runner, HELP["runner"]),
        ]
        if shortcut:
            rows.insert(0, ("Name", name, "Name shown in the desktop menu"))
        for index, (label, widget, tooltip) in enumerate(rows):
            label_widget = Gtk.Label(label=label, xalign=1.0)
            label_widget.set_tooltip_text(tooltip)
            widget.set_tooltip_text(tooltip)
            grid.attach(label_widget, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        dialog.show_all()
        result = dialog.run()
        values = (
            name.get_text().strip() if shortcut else "",
            file_button.get_filename() or "", args.get_text(), runner.get_active_id() or "",
        )
        dialog.destroy()
        return values if result == Gtk.ResponseType.OK else None

    def on_prefix_run_exe(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        values = self._prefix_run_dialog(f"Run EXE in {prefix['name']}", shortcut=False)
        if not values or not values[1]:
            return
        runner = next((r for r in self.ctx.runners if r.id == values[3]), None)
        if not runner:
            self.show_error("Choose an installed Wine or Proton runner")
            return
        try:
            preview = describe_run(
                values[1], values[2], runner, prefix, self.ctx.settings, self.ctx.tools,
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if not self.confirm_action("Run executable", preview):
            self.log("EXE run cancelled")
            return

        def task() -> None:
            proc = run_exe(
                values[1], values[2], runner, prefix,
                self.ctx.settings, self.ctx.paths, self.ctx.tools,
                wait=True, log_callback=self.log,
            )
            self.log(f"EXE exited with status {getattr(proc, 'returncode', '-')}")

        self.async_task(task)

    def on_prefix_shortcut(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        values = self._prefix_run_dialog(f"Create shortcut in {prefix['name']}", shortcut=True)
        if not values or not values[1]:
            return
        try:
            path = create_shortcut(
                values[0], values[1], values[2], prefix, values[3] or None, self.ctx.paths,
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.log(f"Created prefix shortcut: {path}")

    def on_create_prefix(self, _widget: Any = None) -> None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Create prefix", transient_for=self.window, modal=True)
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        dialog.get_content_area().add(grid)
        name = Gtk.Entry()
        name.set_tooltip_text("Name shown for this prefix in EloWineTool")
        arch = self.choice_combo([("win64", "win64"), ("win32", "win32")], "win64")
        arch.set_tooltip_text("Prefix architecture; choose the one expected by the game")
        runner = self.choice_combo(self.runner_options(PREFIX_TYPES))
        runner.set_tooltip_text(HELP["runner"])
        for index, (label, widget, tooltip) in enumerate((
            ("Name", name, "Name shown for this prefix in EloWineTool"),
            ("Architecture", arch, "Prefix architecture; choose the one expected by the game"),
            ("Runner", runner, HELP["runner"]),
        )):
            label_widget = Gtk.Label(label=label, xalign=1.0)
            label_widget.set_tooltip_text(tooltip)
            widget.set_tooltip_text(tooltip)
            grid.attach(label_widget, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        dialog.show_all()
        result = dialog.run()
        values = (name.get_text().strip(), arch.get_active_id(), runner.get_active_id())
        dialog.destroy()
        if result != Gtk.ResponseType.OK or not values[0]:
            return

        def task() -> None:
            prefix = create_prefix(values[0], self.ctx.store, self.ctx.settings, self.ctx.paths, self.ctx.runners, runner_id=values[2], arch=values[1] or "win64")
            self.log(f"Created prefix {prefix['name']} at {prefix['path']}")
            self.GLib.idle_add(self.refresh_prefixes)

        self.async_task(task)

    def on_delete_prefix(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window, flags=0, message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.YES_NO,
            text=f"Delete prefix {prefix['name']} and its files?",
        )
        if dialog.run() == self.Gtk.ResponseType.YES:
            delete_prefix(prefix["id"], self.ctx.store, remove_files=True)
            self.log(f"Deleted prefix {prefix['name']}")
            self.refresh_prefixes()
        dialog.destroy()

    def on_prefix_tool(self, tool: str) -> Callable[[Any], None]:
        def handler(_widget: Any) -> None:
            prefix = self._selected_prefix()
            if not prefix:
                return
            runner = next((r for r in self.ctx.runners if r.id == prefix.get("runner_id")), None)
            if not runner:
                self.show_error("Prefix runner not available")
                return
            args = ["-u"] if tool == "repair" else []

            def task() -> None:
                proc = run_prefix_tool(runner, prefix, "wineboot" if tool == "repair" else tool, args, self.ctx.settings, self.ctx.tools)
                self.log(f"{tool} exited with {proc.returncode}")
                if proc.stderr:
                    self.log(proc.stderr.strip())

            self.async_task(task)

        return handler

    def on_prefix_config(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        Gtk = self.Gtk
        values = prefix_config_values(prefix)
        dialog = Gtk.Dialog(title=f"Configure {prefix['name']}", transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        content = dialog.get_content_area()
        content.pack_start(
            self.hint(
                "These fields update EloWineTool's prefix metadata and environment. "
                "Use winecfg or the verb tools for direct prefix changes."
            ),
            False, False, 0,
        )
        content.add(grid)

        windows = Gtk.Entry(text=values["windows_version"])
        windows.set_placeholder_text("win10, win81, win8, win7 or blank")
        windows.set_tooltip_text(
            "Windows version reported to games, or blank to keep Wine's default"
        )
        dll_overrides = Gtk.Entry(text=values["dll_overrides"])
        dll_overrides.set_tooltip_text(HELP["dll_overrides"])
        renderer = self.choice_combo(
            [(item, item) for item in PREFIX_CONFIG_CHOICES["renderer"]], values["renderer"],
        )
        audio = self.choice_combo(
            [(item, item) for item in PREFIX_CONFIG_CHOICES["audio"]], values["audio"],
        )
        fsync = self.choice_combo(
            [(item, item) for item in PREFIX_CONFIG_CHOICES["fsync"]], values["fsync"],
        )
        for widget, help_key in (
            (renderer, "renderer"), (audio, "audio"), (fsync, "sync"),
        ):
            widget.set_tooltip_text(HELP[help_key])
        dxvk = Gtk.CheckButton(label="DXVK")
        dxvk.set_active(bool(values["dxvk"]))
        dxvk.set_tooltip_text(HELP["dxvk"])
        vkd3d = Gtk.CheckButton(label="VKD3D")
        vkd3d.set_active(bool(values["vkd3d"]))
        vkd3d.set_tooltip_text(HELP["vkd3d"])
        enhancements = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        enhancements.pack_start(dxvk, False, False, 0)
        enhancements.pack_start(vkd3d, False, False, 0)
        virtual_desktop = Gtk.Entry(text=values["virtual_desktop"])
        virtual_desktop.set_tooltip_text(HELP["virtual_desktop"])
        env_view = Gtk.TextView()
        env_view.get_buffer().set_text(values["env"])
        env_view.set_tooltip_text(HELP["env"])
        env_scrolled = Gtk.ScrolledWindow()
        env_scrolled.add(env_view)
        env_scrolled.set_min_content_height(100)
        notes = Gtk.Entry(text=values["notes"])
        notes.set_tooltip_text(HELP["notes"])

        rows = [
            ("Windows version", windows, "Windows version reported to games"),
            ("DLL overrides", dll_overrides, HELP["dll_overrides"]),
            ("Renderer", renderer, HELP["renderer"]),
            ("Audio", audio, HELP["audio"]),
            ("Sync", fsync, HELP["sync"]),
            ("Rendering", enhancements, "Optional DirectX translation layers"),
            ("Virtual desktop", virtual_desktop, HELP["virtual_desktop"]),
            ("Environment", env_scrolled, HELP["env"]),
            ("Notes", notes, HELP["notes"]),
        ]
        for index, (label, widget, tooltip) in enumerate(rows):
            label_widget = Gtk.Label(label=label, xalign=1.0)
            label_widget.set_tooltip_text(tooltip)
            widget.set_tooltip_text(tooltip)
            grid.attach(label_widget, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        dialog.show_all()
        result = dialog.run()
        if result != Gtk.ResponseType.OK:
            dialog.destroy()
            return
        edits = {
            "windows_version": windows.get_text(),
            "dll_overrides": dll_overrides.get_text(),
            "renderer": renderer.get_active_id() or "auto",
            "audio": audio.get_active_id() or "auto",
            "fsync": fsync.get_active_id() or "auto",
            "dxvk": dxvk.get_active(),
            "vkd3d": vkd3d.get_active(),
            "virtual_desktop": virtual_desktop.get_text(),
            "env": self._buffer_text(env_view),
            "notes": notes.get_text(),
        }
        dialog.destroy()
        try:
            changes = build_prefix_changes(edits)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.ctx.store.update_prefix(prefix["id"], changes)
        self.log(f"Saved configuration for prefix {prefix['name']}")

    def on_prefix_verb_browser(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return

        def task() -> None:
            try:
                verbs = list_verbs(self.ctx.tools.get("winetricks"))
            except EWTError as exc:
                self.GLib.idle_add(self.show_error, str(exc))
                return
            self.GLib.idle_add(self._show_verb_browser, prefix, verbs)

        self.async_task(task)

    def _show_verb_browser(self, prefix: dict[str, Any], verbs: list[Any]) -> None:
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="winetricks verb browser", transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Save set", Gtk.ResponseType.APPLY,
            "Apply verbs", Gtk.ResponseType.OK,
        )
        search = Gtk.Entry()
        search.set_placeholder_text("Search verbs")
        search.set_tooltip_text("Filter verb ID, category, and description")
        store = Gtk.ListStore(str, str, str, str)
        for verb in verbs:
            store.append([
                verb.id, verb.category, verb.description,
                "yes" if verb.downloadable else "no",
            ])
        filtered = store.filter_new()

        def visible(model: Any, iterator: Any, _data: Any) -> bool:
            needle = search.get_text().strip().lower()
            if not needle:
                return True
            row = model[iterator]
            return needle in " ".join([row[0], row[1], row[2]]).lower()

        filtered.set_visible_func(visible)
        view = Gtk.TreeView(model=filtered)
        for index, title in enumerate(("Verb", "Category", "Description", "Download")):
            view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=index))
        view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        view.set_tooltip_text("Select one or more verbs. " + HELP["download_column"])
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(view)
        scrolled.set_min_content_height(320)

        saved_options = [("", "(none)")]
        saved_options.extend(
            (set_id, f"{item['name']}: {' '.join(item['verbs'])}")
            for set_id, item in self.ctx.store.verb_sets().items()
        )
        saved = self.choice_combo(saved_options, "")
        saved.set_tooltip_text(HELP["saved_verbs"])
        manual = Gtk.Entry()
        manual.set_placeholder_text("Or type verbs, separated by spaces")
        manual.set_tooltip_text("Space-separated verb IDs added to the selected rows")

        content = dialog.get_content_area()
        content.pack_start(self.hint(HELP["verb_browser"]), False, False, 0)
        content.add(search)
        content.add(saved)
        content.add(self.hint(HELP["saved_verbs"]))
        content.add(manual)
        content.add(scrolled)

        selection = view.get_selection()

        def load_saved(_widget: Any) -> None:
            set_id = saved.get_active_id()
            record = self.ctx.store.get_verb_set(set_id) if set_id else None
            search.set_text("")
            selection.unselect_all()
            if not record:
                return
            wanted = set(record.get("verbs", []))

            def select(model: Any, _path: Any, iterator: Any) -> None:
                if model[iterator][0] in wanted:
                    selection.select_iter(iterator)

            filtered.foreach(select)

        saved.connect("changed", load_saved)
        search.connect("changed", lambda _widget: filtered.refilter())

        def selected_verbs() -> list[str]:
            model, paths = selection.get_selected_rows()
            chosen = [model[model.get_iter(path)][0] for path in paths]
            return normalize_verbs([*chosen, manual.get_text()])

        dialog.set_default_size(820, 620)
        dialog.show_all()
        result = dialog.run()
        try:
            chosen = selected_verbs() if result != Gtk.ResponseType.CANCEL else []
        except EWTError as exc:
            dialog.destroy()
            self.show_error(str(exc))
            return
        dialog.destroy()
        if result == Gtk.ResponseType.CANCEL:
            return
        if result == Gtk.ResponseType.APPLY:
            name = self._ask_text("Save verb set", "Set name")
            if name:
                saved_record = save_verb_set(self.ctx.store, name, chosen)
                self.log(f"Saved verb set {saved_record['name']}")
            return

        runner = next((r for r in self.ctx.runners if r.id == prefix.get("runner_id")), None)
        if not runner:
            self.show_error("Prefix runner not available")
            return
        tool = self.ctx.tools.get("winetricks") or "winetricks"
        preview = describe_apply(prefix, chosen, tool)
        if not self.confirm_changes(
            f"Apply {len(chosen)} verb(s) to prefix {prefix['name']} at {prefix['path']}?\n\n{preview}"
        ):
            self.log("winetricks cancelled")
            return

        def task() -> None:
            proc = apply_verbs(
                runner, prefix, chosen, self.ctx.settings, self.ctx.tools, timeout=900,
            )
            self.log(f"winetricks exited with {proc.returncode}")
            self.log((proc.stdout or "") + (proc.stderr or ""))

        self.async_task(task)

    def on_prefix_winetricks(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            return
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Enter winetricks verbs", transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Review & apply verbs", Gtk.ResponseType.OK,
        )
        entry = Gtk.Entry()
        entry.set_placeholder_text("d3dx9 vcrun2022")
        entry.set_tooltip_text("Space-separated winetricks verb IDs")
        content = dialog.get_content_area()
        content.pack_start(self.hint(HELP["quick_verbs"]), False, False, 0)
        content.add(Gtk.Label(label="Verbs (space separated)", xalign=1.0))
        content.add(entry)
        dialog.show_all()
        result = dialog.run()
        text = entry.get_text().strip()
        dialog.destroy()
        if result != Gtk.ResponseType.OK:
            return
        try:
            verbs = normalize_verbs([text])
        except EWTError as exc:
            self.show_error(str(exc))
            return
        runner = next((r for r in self.ctx.runners if r.id == prefix.get("runner_id")), None)
        if not runner:
            return
        preview = describe_apply(
            prefix, verbs, self.ctx.tools.get("winetricks") or "winetricks",
        )
        if not self.confirm_changes(
            f"Apply {len(verbs)} verb(s) to prefix {prefix['name']} at {prefix['path']}?\n\n{preview}"
        ):
            self.log("winetricks cancelled")
            return

        def task() -> None:
            proc = apply_verbs(
                runner, prefix, verbs, self.ctx.settings, self.ctx.tools, timeout=900,
            )
            self.log(f"winetricks exited with {proc.returncode}")
            self.log((proc.stdout or "") + (proc.stderr or ""))

        self.async_task(task)

    # -- Config bridge --------------------------------------------------
    def _build_config_tab(self) -> None:
        Gtk = self.Gtk
        lutris_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        lutris_page.set_border_width(8)
        lutris_page.pack_start(
            self.hint("Inspect and edit Lutris game config files. Writes show a diff and create a backup."),
            False, False, 0,
        )
        self.lutris_config_store, lutris_view = self.make_tree(
            ["ID", "Name", "Runner", "Prefix", "Wine version", "Config file"],
            [str, str, str, str, str, str],
        )
        lutris_scrolled = Gtk.ScrolledWindow()
        lutris_scrolled.add(lutris_view)
        lutris_scrolled.set_min_content_height(180)
        self.lutris_config_view = lutris_view
        lutris_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Refresh config views", self.on_refresh_config, HELP["config_refresh"]),
            ("Lutris details", self.on_lutris_config_info, "Show the selected Lutris game's config values"),
            ("Edit Lutris config", self.on_lutris_config_edit, "Preview and edit the selected Lutris game config"),
        ):
            lutris_toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        lutris_page.pack_start(lutris_toolbar, False, False, 0)
        lutris_page.pack_start(lutris_scrolled, True, True, 0)

        launcher_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        launcher_page.set_border_width(8)
        launcher_page.pack_start(
            self.hint("Launcher configuration (read-only): select a row and open details."),
            False, False, 0,
        )
        self.launcher_config_store, launcher_view = self.make_tree(
            ["Launcher", "Name", "Config file", "Summary"], [str, str, str, str],
        )
        launcher_scrolled = Gtk.ScrolledWindow()
        launcher_scrolled.add(launcher_view)
        launcher_scrolled.set_min_content_height(140)
        self.launcher_config_view = launcher_view
        launcher_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        launcher_toolbar.pack_start(
            self.button(
                "Launcher config details", self.on_launcher_config_info,
                "Show the selected launcher config view",
            ), False, False, 0,
        )
        launcher_page.pack_start(launcher_toolbar, False, False, 0)
        launcher_page.pack_start(launcher_scrolled, True, True, 0)

        installer_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        installer_page.set_border_width(8)
        installer_page.pack_start(
            self.hint(
                "Installer scripts (metadata only; never executed or downloaded). "
                "Inspect a local YAML or POL file to record its metadata."
            ),
            False, False, 0,
        )
        self.installer_views: dict[str, Any] = {}
        self.installer_store, installer_view = self.make_tree(
            ["File", "Kind", "Name", "Version", "Warnings"],
            [str, str, str, str, str],
        )
        installer_scrolled = Gtk.ScrolledWindow()
        installer_scrolled.add(installer_view)
        installer_scrolled.set_min_content_height(140)
        self.installer_view = installer_view
        installer_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        installer_toolbar.pack_start(
            self.button(
                "Inspect installer file", self.on_inspect_installer,
                "Read a local installer script without executing or downloading anything",
            ), False, False, 0,
        )
        installer_toolbar.pack_start(
            self.button("Installer details", self.on_installer_info, "Show the selected installer metadata"),
            False, False, 0,
        )
        installer_page.pack_start(installer_toolbar, False, False, 0)
        installer_page.pack_start(installer_scrolled, True, True, 0)

        known_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        known_page.set_border_width(8)
        known_page.pack_start(self.hint(HELP["known_configs"]), False, False, 0)
        self.known_config_store, known_config_view = self.make_tree(
            ["ID", "Name", "Launcher", "Match", "Settings"], [str] * 5,
        )
        known_scrolled = Gtk.ScrolledWindow()
        known_scrolled.add(known_config_view)
        known_scrolled.set_min_content_height(140)
        self.known_config_view = known_config_view
        known_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Refresh known configs", self.on_refresh_known_configs, HELP["config_refresh"]),
            ("Known config details", self.on_known_config_info, "Show the selected config and its local matches"),
            ("Import known config file", self.on_import_known_config, HELP["known_config_import"]),
            ("Apply selected known config", self.on_apply_known_config, "Preview and apply local launcher changes"),
            ("Remove selected known config", self.on_remove_known_config, "Remove an imported record after confirmation"),
        ):
            known_toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        known_page.pack_start(known_toolbar, False, False, 0)
        known_page.pack_start(known_scrolled, True, True, 0)

        # Performance profiles and config portability share this slot so the
        # preset system can build on the same JSON profile format later.
        self.config_tools = Gtk.Notebook()
        self.config_tools.append_page(lutris_page, Gtk.Label(label="Lutris"))
        self.config_tools.append_page(launcher_page, Gtk.Label(label="Launchers"))
        self.config_tools.append_page(
            installer_page, Gtk.Label(label="Installer metadata"),
        )
        self.config_tools.append_page(known_page, Gtk.Label(label="Known configs"))
        self.config_tools.append_page(
            self._build_config_profiles_panel(), Gtk.Label(label="Profiles"),
        )
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.pack_start(self.config_tools, True, True, 0)
        self._add_page("config", outer)

    def _build_config_profiles_panel(self) -> Any:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Performance profiles</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(
            self.hint(HELP["profile_fields"] + " " + HELP["profile_selection"]),
            False, False, 0,
        )
        form = Gtk.Grid(column_spacing=6, row_spacing=6)
        self.profile_name_entry = Gtk.Entry()
        self.profile_name_entry.set_placeholder_text("Profile name")
        self.profile_name_entry.set_tooltip_text("Name shown in the saved profile list")
        self.profile_hud_entry = Gtk.Entry()
        self.profile_hud_entry.set_placeholder_text("DXVK HUD (e.g. fps,devinfo)")
        self.profile_hud_entry.set_tooltip_text("Comma-separated DXVK HUD pages, or blank to disable")
        self.profile_cap_entry = Gtk.Entry()
        self.profile_cap_entry.set_placeholder_text("Frame cap")
        self.profile_cap_entry.set_tooltip_text("Numeric frame-rate cap, or blank to leave unchanged")
        self.profile_mangohud = Gtk.CheckButton(label="MangoHud")
        self.profile_mangohud.set_tooltip_text("Include the MangoHud overlay in this preset")
        self.profile_vkbasalt = Gtk.CheckButton(label="vkBasalt")
        self.profile_vkbasalt.set_tooltip_text("Include vkBasalt post-processing in this preset")
        self.profile_fsr = Gtk.CheckButton(label="Wine FSR")
        self.profile_fsr.set_tooltip_text("Enable the Wine FSR scaling option in this preset")
        self.profile_sync = self.choice_combo(
            [(mode, mode) for mode in SYNC_MODES], "auto",
        )
        self.profile_sync.set_tooltip_text(HELP["sync"])
        row = 0
        for label, widget in (
            ("Name", self.profile_name_entry),
            ("DXVK HUD", self.profile_hud_entry),
            ("Frame cap", self.profile_cap_entry),
            ("Sync", self.profile_sync),
        ):
            form.attach(Gtk.Label(label=label, xalign=1.0), 0, row, 1, 1)
            form.attach(widget, 1, row, 1, 1)
            row += 1
        form.attach(self.profile_mangohud, 1, row, 1, 1)
        form.attach(self.profile_vkbasalt, 2, row, 1, 1)
        form.attach(self.profile_fsr, 3, row, 1, 1)
        box.pack_start(form, False, False, 0)
        form_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        form_toolbar.pack_start(self.button("Save preset", self.on_profile_save), False, False, 0)
        box.pack_start(form_toolbar, False, False, 0)
        self.profile_store, view = self.make_tree(
            ["ID", "Name", "Sync", "Features"], [str] * 4,
        )
        self.profile_view = view
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(view)
        scrolled.set_min_content_height(180)
        box.pack_start(scrolled, True, True, 0)
        self.profile_status = Gtk.Label(label="", xalign=0.0)
        box.pack_start(self.profile_status, False, False, 0)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, handler, tooltip in (
            ("Preview selection", self.on_profile_preview, "Preview the selected preset for the current game or prefix selection"),
            ("Apply to selected game", self.on_profile_apply_game, "Use the game selected on the Games tab"),
            ("Apply to selected prefix", self.on_profile_apply_prefix, "Use the prefix selected on the Prefixes tab"),
            ("Apply globally", self.on_profile_apply_global, "Update global default preferences"),
            ("Remove profile", self.on_profile_remove, "Delete the selected performance profile"),
        ):
            toolbar.pack_start(self.button(label, handler, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        return box

    def _profile_id(self) -> str | None:
        row = self.selected(self.profile_view)
        return str(row[0]) if row and row[0] else None

    def _profile_form_values(self) -> dict[str, Any]:
        values = {
            "dxvk_hud": self.profile_hud_entry.get_text(),
            "frame_cap": self.profile_cap_entry.get_text(),
            "mangohud": self.profile_mangohud.get_active(),
            "vkbasalt": self.profile_vkbasalt.get_active(),
            "fsr": self.profile_fsr.get_active(),
            "sync_mode": self.profile_sync.get_active_id() or "auto",
        }
        return normalize_profile(values)

    def refresh_profiles(self) -> None:
        self.profile_store.clear()
        for key, profile in self.ctx.settings.get("performance_profiles", {}).items():
            features = ", ".join(
                name for name, enabled in (
                    ("MangoHud", profile.get("mangohud")),
                    ("vkBasalt", profile.get("vkbasalt")),
                    ("FSR", profile.get("fsr")),
                ) if enabled
            ) or "-"
            self.profile_store.append([
                key, str(profile.get("name", key)),
                str(profile.get("sync_mode", "auto")), features,
            ])

    def on_profile_save(self, _widget: Any = None) -> None:
        name = self.profile_name_entry.get_text().strip()
        if not name:
            self.show_error("Enter a profile name")
            return
        try:
            record = save_performance_profile(
                self.ctx.settings, name, self._profile_form_values(),
            )
            self.ctx.settings.save()
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.refresh_profiles()
        self.profile_status.set_text(f"Saved {record['name']}")

    def _apply_profile(self, game_id: str | None, prefix_id: str | None) -> None:
        profile_id = self._profile_id()
        if not profile_id:
            self.show_error("Select a performance profile first")
            return
        try:
            result = apply_performance_profile(
                self.ctx.settings, profile_id, self.ctx.store,
                game_id, prefix_id, confirm=self.confirm_changes, log=self.log,
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if result:
            self.refresh_games()
            self.refresh_prefixes()
            self.profile_status.set_text(f"Applied {profile_id}")

    def on_profile_preview(self, _widget: Any = None) -> None:
        profile_id = self._profile_id()
        profiles = self.ctx.settings.get("performance_profiles", {})
        profile = profiles.get(profile_id) if profile_id else None
        if not profile:
            self.show_error("Select a performance profile first")
            return
        game = None
        prefix = None
        row = self.selected(self.games_view)
        if row and row[0]:
            game = self.ctx.store.get_game(str(row[0]))
        else:
            prefix = self._selected_prefix()
        self.show_info(describe_performance_profile(
            profile, (game or prefix or {}).get("name", "global preferences"),
            game, prefix,
        ))

    def on_profile_apply_game(self, _widget: Any = None) -> None:
        row = self.selected(self.games_view)
        if not row or not row[0]:
            self.show_error("Select a game on the Games page first")
            return
        self._apply_profile(str(row[0]), None)

    def on_profile_apply_prefix(self, _widget: Any = None) -> None:
        prefix = self._selected_prefix()
        if not prefix:
            self.show_error("Select a prefix on the Prefixes page first")
            return
        self._apply_profile(None, prefix["id"])

    def on_profile_apply_global(self, _widget: Any = None) -> None:
        self._apply_profile(None, None)

    def on_profile_remove(self, _widget: Any = None) -> None:
        profile_id = self._profile_id()
        if not profile_id:
            self.show_error("Select a performance profile first")
            return
        if not self.confirm_action("Remove profile", f"Remove performance profile {profile_id}?"):
            return
        try:
            remove_performance_profile(self.ctx.settings, profile_id)
            self.ctx.settings.save()
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.refresh_profiles()
        self.profile_status.set_text(f"Removed {profile_id}")

    def refresh_config(self) -> None:
        self.refresh_lutris_configs()
        self.refresh_launcher_configs()
        self.refresh_known_configs()
        self.refresh_profiles()

    def refresh_lutris_configs(self) -> None:
        self.lutris_config_entries = lutris_configs()
        self.lutris_config_store.clear()
        for entry in self.lutris_config_entries:
            info = describe_lutris_config(entry)
            self.lutris_config_store.append([
                entry.key, entry.name, entry.runner,
                str(info["prefix"] or "-"), str(info["wine_version"] or "-"),
                str(info["config_file"]),
            ])

    def refresh_launcher_configs(self) -> None:
        self.launcher_config_entries = launcher_config_views()
        self.launcher_config_store.clear()
        for view in self.launcher_config_entries:
            self.launcher_config_store.append([
                view.launcher, view.name, view.config_file,
                ", ".join(f"{key}={value}" for key, value in view.data.items()),
            ])

    def _selected_lutris_config(self) -> Any | None:
        row = self.selected(self.lutris_config_view)
        if not row:
            return None
        return next(
            (item for item in self.lutris_config_entries if item.key == row[0]), None,
        )

    def _selected_launcher_config(self) -> Any | None:
        row = self.selected(self.launcher_config_view)
        if not row:
            return None
        return next(
            (
                item for item in self.launcher_config_entries
                if item.launcher == row[0] and item.name == row[1]
            ),
            None,
        )

    def on_refresh_config(self, _widget: Any = None) -> None:
        def task() -> None:
            self.GLib.idle_add(self.refresh_config)
            self.log("Configuration views refreshed")

        self.async_task(task)

    def on_lutris_config_info(self, _widget: Any = None) -> None:
        entry = self._selected_lutris_config()
        if not entry:
            return
        info = describe_lutris_config(entry)
        self.show_info("\n".join(f"{key}: {value}" for key, value in info.items()))

    def on_lutris_config_edit(self, _widget: Any = None) -> None:
        entry = self._selected_lutris_config()
        if not entry:
            return
        Gtk = self.Gtk
        info = describe_lutris_config(entry)
        dialog = Gtk.Dialog(
            title=f"Configure {entry.name}", transient_for=self.window, modal=True,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Preview changes", Gtk.ResponseType.OK,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        content = dialog.get_content_area()
        content.pack_start(
            self.hint(
                "Changes are previewed and written to Lutris config with a timestamped backup. "
                "Lutris remains the owner of these files."
            ),
            False, False, 0,
        )
        content.add(grid)
        fields = {
            "exe": Gtk.Entry(text=str(info["exe"] or "")),
            "args": Gtk.Entry(text=str(info["args"] or "")),
            "prefix": Gtk.Entry(text=str(info["prefix"] or "")),
            "working_dir": Gtk.Entry(text=str(info["working_dir"] or "")),
            "wine_version": Gtk.Entry(text=str(info["wine_version"] or "")),
        }
        field_help = {
            "exe": "Executable path recorded in this Lutris config",
            "args": HELP["args"],
            "prefix": "Prefix path recorded in this Lutris config",
            "working_dir": HELP["workdir"],
            "wine_version": "Wine/Proton version requested by this Lutris game",
        }
        for key, widget in fields.items():
            widget.set_tooltip_text(field_help[key])
        toggles = {}
        toggle_help = {
            "dxvk": HELP["dxvk"], "vkd3d": HELP["vkd3d"],
            "fsync": HELP["sync"], "esync": HELP["sync"],
        }
        for key, label in (
            ("dxvk", "DXVK"), ("vkd3d", "VKD3D"),
            ("fsync", "FSync"), ("esync", "ESync"),
        ):
            button = Gtk.CheckButton(label=label)
            button.set_tooltip_text(toggle_help[key])
            try:
                button.set_active(parse_bool(info.get(key, False)))
            except EWTError:
                button.set_active(False)
            toggles[key] = button
        enhancements = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        for key in ("dxvk", "vkd3d", "fsync", "esync"):
            enhancements.pack_start(toggles[key], False, False, 0)
        env_view = Gtk.TextView()
        env_view.get_buffer().set_text("\n".join(
            f"{key}={value}" for key, value in (info.get("env") or {}).items()
        ))
        env_view.set_tooltip_text(HELP["env"])
        env_scrolled = Gtk.ScrolledWindow()
        env_scrolled.add(env_view)
        env_scrolled.set_min_content_height(100)

        rows = [
            ("Executable", fields["exe"], field_help["exe"]),
            ("Arguments", fields["args"], HELP["args"]),
            ("Prefix", fields["prefix"], field_help["prefix"]),
            ("Working directory", fields["working_dir"], HELP["workdir"]),
            ("Wine/Proton version", fields["wine_version"], field_help["wine_version"]),
            ("Enhancements", enhancements, "Optional rendering and synchronization settings"),
            ("Environment", env_scrolled, HELP["env"]),
        ]
        for index, (label, widget, tooltip) in enumerate(rows):
            label_widget = Gtk.Label(label=label, xalign=1.0)
            label_widget.set_tooltip_text(tooltip)
            widget.set_tooltip_text(tooltip)
            grid.attach(label_widget, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        dialog.show_all()
        result = dialog.run()
        if result != Gtk.ResponseType.OK:
            dialog.destroy()
            return
        values: dict[str, Any] = {
            key: widget.get_text() for key, widget in fields.items()
        }
        values.update({key: button.get_active() for key, button in toggles.items()})
        values["env"] = self._buffer_text(env_view)
        dialog.destroy()
        try:
            change = propose_lutris_change(entry, values)
            preview = preview_changes([change])
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if not preview:
            self.log("No Lutris config changes")
            return
        if not self.confirm_changes(preview):
            self.log("Lutris config write cancelled")
            return
        report = apply_lutris_config(entry, values, confirm=lambda _: True, log=self.log)
        if report.updated:
            self.log(f"Updated {entry.name}; backup: {report.backups[0].name}")
            self.refresh_lutris_configs()

    def on_launcher_config_info(self, _widget: Any = None) -> None:
        view = self._selected_launcher_config()
        if view:
            self.show_info(describe_view(view))

    def on_inspect_installer(self, _widget: Any = None) -> None:
        path = self._ask_file("Inspect local installer script (read-only)")
        if not path:
            return
        try:
            view = inspect_script(path)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        data = view.to_dict()
        self.installer_views[data["source_file"]] = view
        self.installer_store.append([
            data["source_file"],
            data["source_kind"],
            data.get("name") or data.get("title") or "(unnamed)",
            data.get("version") or data.get("wine_version") or "-",
            str(len(data["warnings"])),
        ])
        summary = summarize_install_scripts([view])
        self.log(
            f"Inspected {summary['count']} installer script; nothing was executed or downloaded."
        )

    def on_installer_info(self, _widget: Any = None) -> None:
        row = self.selected(self.installer_view)
        if not row:
            return
        view = self.installer_views.get(row[0])
        if not view:
            return
        data = view.to_dict()
        self.show_info("\n".join(
            f"{key}: {value}" for key, value in data.items()
        ) + "\n\nMetadata only; no script was executed.")

    def refresh_known_configs(self) -> None:
        self.known_config_store.clear()
        records = self.ctx.store.known_configs()
        for config_id, config in sorted(records.items()):
            match = ", ".join(
                f"{key}: {', '.join(str(value) for value in values)}"
                for key, values in sorted((config.get("match") or {}).items())
            )
            settings = ", ".join(
                f"{key}={value}"
                for key, value in sorted((config.get("settings") or {}).items())
            )
            self.known_config_store.append([
                config_id, str(config.get("name") or ""),
                str(config.get("launcher") or ""), match, settings,
            ])

    def on_refresh_known_configs(self, _widget: Any = None) -> None:
        self.refresh_known_configs()
        self.log("Imported known configs refreshed from library state")

    def _selected_known_config(self) -> tuple[str | None, Any | None]:
        row = self.selected(self.known_config_view)
        if not row:
            return None, None
        config_id = str(row[0])
        return config_id, self.ctx.store.get_known_config(config_id)

    def on_known_config_info(self, _widget: Any = None) -> None:
        _config_id, config = self._selected_known_config()
        if not config:
            return
        try:
            entries = resolve_targets(config)
            matches = [describe_resolved(entry, config) for entry in entries]
            preview = apply_preview(config, build_changes(config, entries))
        except EWTError as exc:
            self.show_error(str(exc))
            return
        lines = [describe_known_config(config), f"local matches: {len(matches)}"]
        for index, match in enumerate(matches, start=1):
            lines.append(f"  {index}.")
            lines.extend(
                f"    {key}: {value}"
                for key, value in sorted(match.items(), key=lambda item: str(item[0]))
            )
        lines.extend(["", preview, "", "Read-only; no files were changed."])
        self.show_info("\n".join(lines))

    def on_import_known_config(self, _widget: Any = None) -> None:
        source = self._ask_file("Import a known config file (.json)")
        if source is None:
            return
        try:
            config = read_known_config(source)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if not self.confirm_changes(describe_import(config, self.ctx.store)):
            self.log("Known config import cancelled")
            return
        try:
            result = import_known_config(
                config, self.ctx.store, self.ctx.paths, log=self.log,
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        if result.get("imported"):
            self.show_info(f"Imported known config {result['id']}")
        self.refresh_known_configs()

    def on_apply_known_config(self, _widget: Any = None) -> None:
        _config_id, config = self._selected_known_config()
        if not config:
            return
        try:
            entries = resolve_targets(config)
            active = [
                change for change in build_changes(config, entries)
                if change.changed
            ]
            if not active:
                self.show_info("No local config changes are needed")
                return
            preview = apply_preview(config, active)
            if config.get("launcher") == "steam" and steam_is_running():
                raise EWTError("Steam is running; fully exit Steam before applying Steam known configs")
            if not self.confirm_changes(preview):
                self.log("Known config apply cancelled")
                return
            report = apply_known_config(
                config, active, confirm=lambda _: True, log=self.log,
            )
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.log(f"Applied known config {config['id']} to {len(report.updated)} local config(s)")

    def on_remove_known_config(self, _widget: Any = None) -> None:
        config_id, config = self._selected_known_config()
        if not config:
            return
        preview = f"Remove imported known config {config_id}?\n{describe_known_config(config)}"
        if not self.confirm_changes(preview):
            self.log("Known config removal cancelled")
            return
        backup = backup_if_exists(self.ctx.paths.state_file)
        self.ctx.store.remove_known_config(config_id)
        detail = f"state backup: {backup.name}" if backup else "no prior state file to back up"
        self.log(f"Removed known config {config_id}; {detail}")
        self.refresh_known_configs()

    # -- Fixes ---------------------------------------------------------
    def _build_fixes_tab(self) -> None:
        Gtk = self.Gtk
        self.fixes_store, fixes_view = self.make_tree(
            ["Name", "Kind", "Target", "Ready", "Reviewed"], [str, str, str, str, str],
        )
        scrolled = Gtk.ScrolledWindow()
        scrolled.add(fixes_view)
        self.fixes_view = fixes_view
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, callback, tooltip in (
            ("Scan fixes", self.on_scan_fixes, "Reload curated fix recipes from the configured folder"),
            ("Apply fix", self.on_apply_fix, HELP["fix_scope"]),
            ("Revert last", self.on_revert_fix, "Undo the most recently applied fix"),
            ("Review & enable", self.on_review_fix, HELP["review_fix"]),
            ("Edit recipe", self.on_edit_recipe, "Open the selected recipe in your text editor"),
            ("Fix details", self.on_fix_info, "Show the selected recipe's description and actions"),
            ("Applied history", self.on_fix_history, HELP["fix_history"]),
            ("Open fixes folder", self.on_open_fixes_folder, "Open the configured fixes directory in the file manager"),
            ("Suggest fixes for selection", self.on_suggest_fixes, HELP["suggest_scope"]),
        ):
            toolbar.pack_start(self.button(label, callback, tooltip), False, False, 0)
        box.pack_start(toolbar, False, False, 0)
        box.pack_start(
            self.hint(
                "Fix recipes are advisory metadata. Applying one previews actions and "
                "asks for confirmation; no payloads are downloaded by EloWineTool."
            ),
            False, False, 0,
        )
        box.pack_start(scrolled, True, True, 0)
        self._add_page("fixes", box)

    def on_suggest_fixes(self, _widget: Any = None) -> None:
        game_id = None
        prefix_id = None
        row = self.selected(self.games_view)
        if row and row[0]:
            game_id = str(row[0])
        prefix = self._selected_prefix()
        if prefix:
            prefix_id = prefix["id"]
        if not game_id and not prefix_id:
            self.show_error("Select a game or a prefix first; suggestions use local metadata")
            return
        try:
            report = suggest(self.ctx.store, self.ctx.paths, prefix_id, game_id)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.show_info(describe_suggestions(report))
        self.log("Dependency suggestions are advisory; nothing was installed")

    def refresh_fixes(self) -> None:
        self.fixes_store.clear()
        for recipe in load_recipes(self.ctx.paths):
            self.fixes_store.append([
                recipe.name, recipe.kind, recipe.target,
                "yes" if recipe.ready else "no", "yes" if recipe.reviewed else "no",
            ])

    def _selected_fix(self, row: Any) -> Any | None:
        if not row:
            return None
        return next((r for r in load_recipes(self.ctx.paths) if r.name == row[0]), None)

    def on_scan_fixes(self, _widget: Any = None) -> None:
        def task() -> None:
            created, updated = scan_fixes_dir(self.ctx.settings.get("fixes_dir"), self.ctx.paths)
            self.log(f"Fix scan: {created} new, {updated} updated")
            self.GLib.idle_add(self.refresh_fixes)

        self.async_task(task)

    def on_review_fix(self, _widget: Any = None) -> None:
        recipe = self._selected_fix(self.selected(self.fixes_view))
        if not recipe:
            return
        from .fixes import save_recipe

        recipe.reviewed = True
        recipe.enabled = True
        save_recipe(self.ctx.paths, recipe)
        self.log(f"Reviewed and enabled {recipe.name}")
        self.refresh_fixes()

    def on_edit_recipe(self, _widget: Any = None) -> None:
        recipe = self._selected_fix(self.selected(self.fixes_view))
        if recipe:
            try:
                open_recipe_in_editor(self.ctx.paths, recipe.id)
            except EWTError as exc:
                self.show_error(exc)

    def on_fix_info(self, _widget: Any = None) -> None:
        recipe = self._selected_fix(self.selected(self.fixes_view))
        if not recipe:
            return
        text = "\n".join([
            f"{recipe.name} ({recipe.id})",
            f"Kind: {recipe.kind}  Target: {recipe.target}",
            f"Source: {recipe.source}",
            "",
            recipe.description,
            "",
            "Actions:",
            *[f"  {a.get('type')}: {a.get('source') or a.get('file') or a.get('text', '')}" for a in recipe.actions],
            "",
            recipe.notes,
        ])
        self.show_info(text)

    def on_fix_history(self, _widget: Any = None) -> None:
        applications = self.ctx.store.applications()
        text = format_table(
            ["#", "FIX", "GAME/PREFIX", "APPLIED AT"],
            [
                (index, application.get("fix_name"),
                 application.get("game_id") or application.get("prefix_id") or "-",
                 application.get("applied_at"))
                for index, application in enumerate(applications)
            ],
        )
        self.show_info(text or "No fixes have been applied")
        self.log("Fix history is read-only")

    def on_open_fixes_folder(self, _widget: Any = None) -> None:
        path = expand(self.ctx.settings.get("fixes_dir"))
        if not path.is_dir():
            self.show_error(f"Fixes directory does not exist: {path}")
            return
        if not shutil.which("xdg-open"):
            self.show_info(f"Fixes folder: {path}")
            return
        subprocess.Popen(
            ["xdg-open", str(path)], start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        )
        self.log(f"Opened fixes folder: {path}")

    def on_apply_fix(self, _widget: Any = None) -> None:
        recipe = self._selected_fix(self.selected(self.fixes_view))
        if not recipe:
            return
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title=f"Apply {recipe.name}", transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            "Preview & apply", Gtk.ResponseType.OK,
        )
        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        content = dialog.get_content_area()
        content.pack_start(
            self.hint(
                f"Recipe target: {recipe.target}. Choose the matching game or prefix. "
                "A prefix may be created automatically for a game-target recipe."
            ),
            False, False, 0,
        )
        content.add(grid)
        games = [("", "(none)")] + [
            (g["id"], g["name"]) for g in self.ctx.store.games().values()
            if is_library_game(g)
        ]
        prefixes = [("", "(none)")] + [(p["id"], p["name"]) for p in self.ctx.store.prefixes().values()]
        game_combo = self.choice_combo(games)
        prefix_combo = self.choice_combo(prefixes)
        runner_combo = self.choice_combo(self.runner_options(PREFIX_TYPES))
        target_help = {
            "Game": "Game record used by this recipe, when the recipe targets a game",
            "Prefix": "Prefix record used by this recipe, when the recipe targets a prefix",
            "Runner": "Wine or Proton runner used for any prefix actions",
        }
        for index, (label, widget) in enumerate((
            ("Game", game_combo), ("Prefix", prefix_combo), ("Runner", runner_combo),
        )):
            label_widget = Gtk.Label(label=label, xalign=1.0)
            label_widget.set_tooltip_text(target_help[label])
            widget.set_tooltip_text(target_help[label])
            grid.attach(label_widget, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
        dialog.show_all()
        result = dialog.run()
        values = (game_combo.get_active_id(), prefix_combo.get_active_id(), runner_combo.get_active_id())
        dialog.destroy()
        if result != Gtk.ResponseType.OK:
            return
        game = self.ctx.store.get_game(values[0]) if values[0] else None
        prefix = self.ctx.store.get_prefix(values[1]) if values[1] else None
        if game and not prefix and recipe.target != "game":
            prefix = ensure_game_prefix(game, self.ctx.store, self.ctx.settings, self.ctx.runners)
        runner = next((r for r in self.ctx.runners if r.id == values[2]), None)
        if not runner:
            return

        dry_lines: list[str] = []
        try:
            apply_fix(
                recipe, game, prefix, runner, self.ctx.settings, self.ctx.paths,
                self.ctx.store, self.ctx.tools, dry_run=True, log=dry_lines.append,
            )
        except EWTError as exc:
            self.show_error(exc)
            return
        preview = "\n".join(dry_lines) or f"Apply {recipe.name} to the selected target?"
        if not self.confirm_changes(preview):
            self.log("Fix application cancelled")
            return

        def task() -> None:
            apply_fix(
                recipe, game, prefix, runner, self.ctx.settings, self.ctx.paths,
                self.ctx.store, self.ctx.tools, log=self.log,
            )
            self.log(f"Applied {recipe.name}")

        self.async_task(task)

    def on_revert_fix(self, _widget: Any = None) -> None:
        applications = self.ctx.store.applications()
        if not applications:
            self.show_info("No fixes have been applied")
            return
        last = applications[-1]
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window, flags=0, message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.YES_NO,
            text=f"Revert last applied fix: {last.get('fix_name')}?",
        )
        if dialog.run() == self.Gtk.ResponseType.YES:
            revert_fix(len(applications) - 1, self.ctx.store, log=self.log)
            self.log("Reverted last fix")
        dialog.destroy()

    # -- Settings ------------------------------------------------------
    def _build_settings_tab(self) -> None:
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(8)
        heading = Gtk.Label(label="<b>Settings</b>", xalign=0.0)
        heading.set_use_markup(True)
        box.pack_start(heading, False, False, 0)
        box.pack_start(self.hint(HELP["settings_scope"]), False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8, border_width=12)
        self.settings_widgets: dict[str, Any] = {}

        def add_row(
            index: int, label: str, widget: Any, key: str, tooltip: str | None = None,
        ) -> None:
            label_widget = Gtk.Label(label=label, xalign=1.0)
            if tooltip:
                label_widget.set_tooltip_text(tooltip)
                widget.set_tooltip_text(tooltip)
            grid.attach(label_widget, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)
            self.settings_widgets[key] = widget

        add_row(0, "Fixes folder", Gtk.Entry(), "fixes_dir", HELP["folders"])
        add_row(1, "Prefixes folder", Gtk.Entry(), "prefixes_dir", HELP["folders"])
        add_row(2, "Default runner", Gtk.ComboBoxText(), "default_runner_id", HELP["runner"])
        toggles = (
            ("gamemode", "Use GameMode by default", "Enable GameMode by default for relevant games"),
            ("mangohud", "Use MangoHud by default", "Enable MangoHud by default for relevant games"),
            ("vkbasalt", "Use vkBasalt by default", "Enable vkBasalt by default for relevant games"),
            ("gamescope", "Use Gamescope by default", HELP["gamescope_default"]),
            ("umu", "Use UMU for Proton launches", HELP["umu"]),
        )
        for index, (key, label, tooltip) in enumerate(toggles, start=3):
            add_row(index, "", Gtk.CheckButton(label=label), key, tooltip)
        add_row(
            len(toggles) + 3, "Gamescope arguments", Gtk.Entry(), "gamescope_args",
            HELP["gamescope_args"],
        )
        save = self.button("Save settings", self.on_save_settings, "Store these global preferences")
        grid.attach(save, 1, len(toggles) + 4, 1, 1)
        box.pack_start(grid, False, False, 0)

        imports = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        imports.pack_start(
            self.button("Go to Games for imports", self.open_games_tab, HELP["game_import"]),
            False, False, 0,
        )
        box.pack_start(imports, False, False, 0)

        box.pack_start(
            self.hint(HELP["steam_options"] + " Writes show a preview and create a backup."),
            False, False, 0,
        )
        steam_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        steam_box.pack_start(
            self.button(
                "Edit Steam Launch Options", self.on_edit_steam_options, HELP["steam_options"],
            ),
            False, False, 0,
        )
        steam_box.pack_start(
            self.button(
                "Sync Steam Launch Options", self.on_sync_steam_launch_options,
                "Update matching Steam launch options from current game settings",
            ),
            False, False, 0,
        )
        box.pack_start(steam_box, False, False, 0)

        box.pack_start(self.hint(HELP["portability"]), False, False, 0)
        portability = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, handler, tooltip in (
            ("Export config", self.on_export_config, "Export a portable JSON profile"),
            ("Import config", self.on_import_config, "Import a portable JSON profile after preview"),
        ):
            portability.pack_start(self.button(label, handler, tooltip), False, False, 0)
        box.pack_start(portability, False, False, 0)
        self.config_profile_status = Gtk.Label(label="", xalign=0.0)
        box.pack_start(self.config_profile_status, False, False, 0)

        box.pack_start(self.hint(HELP["update"]), False, False, 0)
        updates = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.update_button = self.button(
            "Check & install update", self.on_update_from_github, HELP["update"],
        )
        self.update_status = Gtk.Label(label=f"Installed: {__version__}", xalign=0.0)
        updates.pack_start(self.update_button, False, False, 0)
        updates.pack_start(
            self.button("Run doctor", self.on_doctor_report, HELP["doctor"]),
            False, False, 0,
        )
        updates.pack_start(self.update_status, False, False, 0)
        box.pack_start(updates, False, False, 0)

        self._add_page("settings", box)

    def on_export_config(self, _widget: Any = None) -> None:
        target = self._ask_file("Export a portable config profile", save=True)
        if target is None:
            return
        if target.suffix.lower() != ".json":
            target = target.with_name(target.name + ".json")
        try:
            profile = create_profile(self.ctx.store, self.ctx.settings)
            if not self.confirm_changes(
                profile_preview(profile) + f"\nWrite to: {target}"
            ):
                return
            path = export_profile(
                profile, target, source_prefix=Path(self.ctx.settings.get("prefixes_dir")),
            )
            self.config_profile_status.set_text(f"Exported config profile to {path}")
            self.log(f"Exported config profile to {path}")
        except EWTError as exc:
            self.show_error(str(exc))

    def on_import_config(self, _widget: Any = None) -> None:
        source = self._ask_file("Choose a portable config profile")
        if source is None:
            return
        try:
            profile = read_profile(source)
            if not self.confirm_changes(import_preview(profile, self.ctx.store)):
                return
            added = import_profile(profile, self.ctx.store, self.ctx.paths, log=self.log)
            self.config_profile_status.set_text(
                "Imported " + ", ".join(f"{count} {name}" for name, count in added.items()) or "Nothing imported"
            )
            self.refresh_all()
        except EWTError as exc:
            self.show_error(str(exc))

    def refresh_settings(self) -> None:
        widgets = self.settings_widgets
        widgets["fixes_dir"].set_text(str(self.ctx.settings.get("fixes_dir", "")))
        widgets["prefixes_dir"].set_text(str(self.ctx.settings.get("prefixes_dir", "")))
        combo = widgets["default_runner_id"]
        combo.remove_all()
        combo.append("", "(auto)")
        for runner_id, label in self.runner_options():
            combo.append(runner_id, label)
        combo.set_active_id(str(self.ctx.settings.get("default_runner_id") or ""))
        for key in ("gamemode", "mangohud", "vkbasalt", "gamescope", "umu"):
            widgets[key].set_active(bool(self.ctx.settings.get(f"preferences.{key}")))
        widgets["gamescope_args"].set_text(str(self.ctx.settings.get("preferences.gamescope_args", "")))

    def on_save_settings(self, _widget: Any = None) -> None:
        widgets = self.settings_widgets
        self.ctx.settings.set("fixes_dir", widgets["fixes_dir"].get_text().strip())
        self.ctx.settings.set("prefixes_dir", widgets["prefixes_dir"].get_text().strip())
        runner = widgets["default_runner_id"].get_active_id()
        self.ctx.settings.set("default_runner_id", runner or None)
        for key in ("gamemode", "mangohud", "vkbasalt", "gamescope", "umu"):
            self.ctx.settings.set(f"preferences.{key}", widgets[key].get_active())
        self.ctx.settings.set("preferences.gamescope_args", widgets["gamescope_args"].get_text().strip())
        self.ctx.settings.save()
        self.log("Settings saved")

    def on_edit_steam_options(self, _widget: Any = None) -> None:
        if steam_is_running():
            self.show_error("Fully exit Steam before changing Launch Options")
            return
        games = [
            game for game in self.ctx.store.games().values()
            if is_library_game(game)
            and str(game.get("steam_appid") or "") not in {"", "0"}
        ]
        if not games:
            self.show_info("No library game has a Steam app ID.")
            return
        Gtk = self.Gtk
        current = steam_launch_options()
        dialog = Gtk.Dialog(title="Steam launch options", transient_for=self.window, modal=True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK, Gtk.ResponseType.OK,
        )
        combo = self.choice_combo([
            (game["id"], f"{game['name']} ({game['steam_appid']})") for game in games
        ])
        entry = Gtk.Entry()
        content = dialog.get_content_area()
        content.add(Gtk.Label(label="Game", xalign=0.0))
        content.add(combo)
        content.add(Gtk.Label(label="Launch Options", xalign=0.0))
        content.add(entry)

        def load(_widget: Any = None) -> None:
            game = next(
                (item for item in games if item["id"] == combo.get_active_id()), None,
            )
            if not game:
                return
            appid = str(game["steam_appid"])
            entry.set_text(
                current.get(appid)
                or expected_steam_launch_options(game, self.ctx.settings, "")
            )

        combo.connect("changed", load)
        load()
        dialog.show_all()
        result = dialog.run()
        chosen = next(
            (item for item in games if item["id"] == combo.get_active_id()), None,
        )
        options = entry.get_text().strip()
        dialog.destroy()
        if result != Gtk.ResponseType.OK or not chosen:
            return
        appid = str(chosen["steam_appid"])
        preview = preview_changes(propose_steam_changes(appid, options))
        if not preview:
            self.show_info("Launch Options are already set to that value.")
            return
        if not self.confirm_changes(preview):
            self.log("Steam Launch Options write cancelled")
            return
        report = apply_steam_options(
            appid, options, confirm=lambda _: True, log=self.log,
        )
        if report.updated:
            self.log(f"Updated Steam Launch Options; backup: {report.backups[0].name}")

    def on_sync_steam_launch_options(self, _widget: Any = None) -> None:
        if steam_is_running():
            self.show_error("Fully exit Steam before syncing Launch Options")
            return

        def task() -> None:
            current = steam_launch_options()
            mapping: dict[str, str] = {}
            for game in self.ctx.store.games().values():
                if not is_library_game(game):
                    continue
                appid = str(game.get("steam_appid") or "")
                if not appid or appid == "0":
                    continue
                existing = current.get(appid, "")
                expected = expected_steam_launch_options(game, self.ctx.settings, existing)
                if expected != existing:
                    mapping[appid] = expected
            if not mapping:
                self.log("All Steam Launch Options already match EloWineTool settings")
                return
            changes = propose_steam_mapping_changes(mapping)
            preview = preview_changes(changes)
            if not preview:
                self.log("No Steam config matched the games needing changes")
                return
            self.GLib.idle_add(self._finish_steam_sync, changes, preview)

        self.async_task(task)

    def _finish_steam_sync(self, changes: list[Any], preview: str) -> None:
        if not self.confirm_changes(preview):
            self.log("Steam Launch Options sync cancelled")
            return

        def task() -> None:
            report = apply_changes(changes, confirm=lambda _: True, log=self.log)
            if report.updated:
                self.log(f"Synced Steam Launch Options in {len(report.updated)} config file(s)")

        self.async_task(task)

    def on_update_from_github(self, _widget: Any = None) -> None:
        self.update_button.set_sensitive(False)
        self.log("Checking GitHub Releases for the latest version...")

        def downloaded(package: UpdatePackage | None) -> None:
            if package is None:
                self.show_error("Could not check GitHub Releases; see the log for details")
                self.update_button.set_sensitive(True)
                return
            if package.version == __version__:
                message = (
                    f"GitHub Releases report {package.version}, the same version as installed.\n"
                    "Reinstall that release anyway?"
                )
            else:
                message = (
                    f"GitHub Release {package.version} is available (installed {__version__}).\n"
                    "Download and install it now?"
                )
            dialog = self.Gtk.MessageDialog(
                transient_for=self.window, flags=0,
                message_type=self.Gtk.MessageType.QUESTION,
                buttons=self.Gtk.ButtonsType.YES_NO,
                text=message,
            )
            response = dialog.run()
            dialog.destroy()
            if response != self.Gtk.ResponseType.YES:
                self.log("Update cancelled")
                self.update_button.set_sensitive(True)
                return

            self.log(f"Applying GitHub Release {package.version}")

            def installed(result: UpdateResult | None) -> None:
                self.update_button.set_sensitive(True)
                if result is None:
                    self.show_error("Update failed; see the log for details")
                    return
                self.update_status.set_text(f"Installed: {result.installed_version}")
                self.show_info(
                    f"Installed EloWineTool {result.installed_version} from GitHub Releases.\n"
                    "Restart EloWineTool to use the updated code."
                )

            self.async_task(lambda: install_update(package, self.ctx.paths, self.log), installed)

        self.async_task(download_update, downloaded)

    def on_doctor_report(self, _widget: Any = None) -> None:
        try:
            report = build_doctor_report(self.ctx)
        except EWTError as exc:
            self.show_error(str(exc))
            return
        self.show_info(describe_doctor_report(report))
        self.log("Doctor report is read-only; nothing was changed")
