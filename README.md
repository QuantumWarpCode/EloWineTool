# EloWineTool

A universal Linux game launcher that collects the games you already own in one CLI and GTK GUI. It discovers the runners and fixes installed on your system, imports game metadata from Steam and other launchers, and launches each title with the right Wine/Proton/emulator command.

**Important scope:** EloWineTool does **not** install games, Wine, Proton, emulators, ROMs or APKs. It finds what is already installed and drives it. Upstream release checks and installer-script inspection are strictly read-only metadata operations; they never download payloads, execute scripts, or change external configs. Runners shown as `uninstalled` in the catalog are reference entries only until you install them with your package manager, Steam, Bottles, ProtonUp-Qt, etc.

## Features

- CLI (`ewt`) and GTK 3 GUI (`ewt gui`) with a cover-art Home grid.
- Runner discovery for Wine forks, Proton/GE-Proton, Steam tools, Waydroid, RetroArch cores, standalone emulators, browsers and native Linux games.
- Bundled runner catalog with installed/uninstalled status and “recommended” filtering.
- Game import from Steam, Bottles, Heroic, itch.io, Lutris, ROM folders, APK folders, Minecraft installations and arbitrary folders of `.exe` files.
- Launcher integration: Bottles/Heroic/itch games use the underlying runner; Lutris games are still handed back to Lutris, with read-only config views and optional backed-up config edits from EloWineTool.
- Lightweight prefix records plus a structured prefix settings editor, `winecfg`, `regedit`, `winetricks` and repair tools for Wine/Proton prefixes.
- Winetricks verb browser with search, dry-run, saved verb sets and no bundled verb payloads.
- Curated fix recipes for a small set of general-purpose Windows compatibility fixes; the third-party files stay outside the repository.
- Optional wrappers: Gamemode, Gamescope, MangoHud, vkBasalt and UMU.
- Steam Launch Options reader/editor with a preview, timestamped backup and explicit confirmation; Steam games still launch through Steam.
- Lutris config bridge that can inspect and update Wine/Proton version, prefix, environment and DXVK/VKD3D/FSync settings with a preview, backup and explicit confirmation.
- Read-only configuration views for Bottles, Heroic, itch.io and Lutris.
- Metadata-only detection of GOG Galaxy, Epic Games Launcher, EA App and Ubisoft Connect as storefront clients; they are never used as runners.
- Per-game controller profile notes with read-only Steam Input/Gamescope handoff summaries; no new remapper is bundled.
- Read-only Lutris installer and PlayOnLinux script inspection, with optional import of inert metadata notes into the library. Scripts are never executed or downloaded.
- Read-only upstream runner availability checks from curated metadata sources or the bundled catalog; no downloads, installs or removals.
- Local cover cache: Steam library art, Lutris/EA App art, Heroic images, Minecraft box art from TheGamesDB, and APK splash screens.
- Self-update from GitHub in Settings; reinstalls the pipx package and refreshes the desktop entry.

## Requirements

### Always required

- Linux
- Python 3.10 or newer
- CLI core: none beyond the Python standard library

### Required for Lutris YAML features

- PyYAML (`python3-yaml` or the `yaml` Python package) is needed to inspect, import and edit Lutris YAML configs, including Lutris known configs.

### Required only for the GUI

- GTK 3
- PyGObject (`python3-gi` plus GTK 3 typelibs)

Examples:

```sh
# Arch / Endeavour / Manjaro
sudo pacman -S python gtk3 python-gobject

# Debian / Ubuntu
sudo apt install python3 python3-gi gir1.2-gtk-3.0
```

### Optional tools EloWineTool can discover

Install only what you actually need:

- Wine family: Wine, Wine-Gecko, Wine-Mono, winetricks, Bottles components, Lutris Wine, Caffe, Vaniglia, Soda, ProtoSoda, Wine-GE
- Proton family: Steam Proton, GE-Proton, Proton CachyOS, Proton EM, DW Proton, ProtonUp-Qt, protontricks
- Steam tools: Luxtorpeda, SteamTinkerLaunch
- Emulators/players: RetroArch + libretro cores, Dolphin, PPSSPP, ScummVM, DOSBox, Ruffle, Chromium
- Android: Waydroid; `libndk` for arm64-only APKs on x86_64
- Wrappers/helpers: gamemode, gamescope, MangoHud, vkBasalt, `umu-run`
- Launchers/metadata sources: Steam, Lutris, Bottles, Heroic, itch.io, GOG Galaxy, Epic Games Launcher, EA App, Ubisoft Connect
- Minecraft: official Java launcher, Prism/MultiMC/PolyMC, BedrockOnLinux, mcpelauncher, or Wine/Bottles Bedrock installs

EloWineTool will still run without these; it simply has fewer runners to offer.

## Install

### Run directly from a checkout

No installation is needed for the CLI:

```sh
git clone <repository-url>
cd <repository-directory>
./bin/ewt doctor
./bin/ewt gui
```

`bin/ewt` adds `src/` to Python's path automatically. The GUI still needs GTK 3 and PyGObject installed from your distribution.

### Install with pipx (recommended)

pipx keeps the tool isolated while still allowing it to see system packages such as PyGObject:

```sh
python3 -m pip install --user pipx   # if pipx is not already installed
pipx ensurepath                      # restart your shell afterwards
make install
```

`make install`:

1. Installs the desktop entry and icon under `$XDG_DATA_HOME` (default `~/.local/share`).
2. Runs `pipx install --system-site-packages --force .` (a normal, non-editable install).
3. Runs `ewt doctor`.

The installed desktop entry uses the absolute path from `pipx environment`, so the application menu entry works even before `pipx ensurepath` is picked up by a new login session.

Afterwards these commands are available:

```sh
ewt
elo-wine-tool
ewt-gui
```

### Install in a virtual environment

If you prefer a venv, include system site packages so GTK/PyGObject remain visible:

```sh
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install -e .
ewt doctor
ewt gui
```

### Remove the installed copy

```sh
make uninstall
```

This removes the pipx install and the desktop menu entry. It does not touch your games, prefixes or settings.

### Update an installed copy

Open **Settings → Check & install update** in the GUI. EloWineTool reads the latest published GitHub Release, asks for confirmation, then downloads that release's source archive, reinstalls the pipx package and refreshes the desktop entry and icon. Your games, prefixes, fixes, settings and library state are not modified. Restart EloWineTool after the update completes.

`pipx` must be available on `PATH`; the updater never asks for a sudo password.

## First run on a fresh machine

```sh
ewt doctor                 # check Python, GTK availability and discovered tools
ewt runners refresh        # scan for installed runners and cores
ewt runners list           # installed and catalog-only runners
ewt runners tools          # helper tools found on PATH
ewt config paths           # show where settings/state will be stored
```

Then launch the GUI and import what you already have:

```sh
ewt gui
```

Suggested order in the GUI:

1. Use the header's **Add** menu → **Import installed Steam games** for Steam games.
2. Use **Add → Import launcher games** for Bottles/Heroic/itch/Lutris games.
3. Use **Add → Import Minecraft** for Java/Bedrock installations.
4. Use **Add → Import ROMs** and **Import APKs** for your collections.
5. Use **Games → Add** or **Add → Scan folder** for standalone games.

All importers are grouped in the header **Add** menu and in **Games → Import games**. The sidebar's **Games** page also hosts them, and **Settings → Go to Games for imports** jumps there. Imports add metadata only; they never install or download games.

Every importer is idempotent: running it again updates existing entries instead of duplicating them.

## CLI overview

Use `--json` **before** the subcommand for machine-readable output:

```sh
ewt --json games list
```

| Area | Examples |
| --- | --- |
| Runners | `ewt runners list`, `ewt runners list --recommended-only`, `ewt runners list --installed-only`, `ewt runners list --uninstalled`, `ewt runners info proton-experimental`, `ewt runners refresh`, `ewt runners tools`, `ewt runners available`, `ewt runners available --offline`, `ewt runners enable <id>`, `ewt runners disable <id>` |
| Prefixes | `ewt prefixes list`, `ewt prefixes create "Test prefix" --runner wine-system --arch win64`, `ewt prefixes config <id>`, `ewt prefixes config <id> windows_version=win10 dxvk=true`, `ewt prefixes health <id>`, `ewt prefixes winecfg <id>`, `ewt prefixes regedit <id>`, `ewt prefixes repair <id>`, `ewt prefixes delete <id>` |
| Winetricks | `ewt verbs list --search d3dx9`, `ewt verbs save "DX 9" d3dx9 dxvk`, `ewt verbs sets`, `ewt verbs apply <prefix-id> --set <set-id> --dry-run`, `ewt prefixes winetricks <prefix-id> vcrun2022 --dry-run` |
| Templates | `ewt templates list`, `ewt templates save "My profile" --from <prefix-id> --set <set-id>`, `ewt templates info <id>`, `ewt templates apply <prefix-id> <template-id> --dry-run`, `ewt templates clone <prefix-id> "Copy" --dry-run`, `ewt templates remove <id>` |
| Prefix EXE | `ewt prefixes run <prefix-id> /path/game.exe --args=--windowed --dry-run`, `ewt prefixes run <prefix-id> /path/game.exe --no-wait`, `ewt prefixes shortcut <prefix-id> /path/game.exe --name "My Game"` |
| Games | `ewt games list`, `ewt games add "My Game" --exe /path/game.exe --runner wine-system`, `ewt games edit <id> protontricks=true`, `ewt games edit <id> 'controller={"backend":"steam-input","notes":"Use community profile"}'`, `ewt games controller <id>`, `ewt games info <id>`, `ewt games remove <id>` |
| Protontricks | `ewt protontricks verbs <game-id> d3dx9 vcrun2022 --dry-run`, `ewt protontricks verbs <game-id> --set <set-id> --yes`, `ewt protontricks launch <game-id> --dry-run`, `ewt protontricks launch <game-id> --exe /path/game.exe --yes` |
| Import/scan | `ewt games import-steam`, `ewt games import-steam-owned`, `ewt games list --installed-only`, `ewt games import-launchers`, `ewt games import-minecraft`, `ewt games import-roms ~/ROMs`, `ewt games import-apks ~/Downloads`, `ewt games scan ~/Games/Wine`, `ewt steam-dependencies` |
| Launch | `ewt games launch <id> --dry-run`, `ewt games launch <id>`, `ewt games launch <id> --no-wait`, `ewt games desktop <id> --dry-run`, `ewt games desktop <id> --yes`, `ewt games desktop --all --dry-run`, `ewt games desktop --all --yes` |
| Steam options | `ewt games steam-launch-options <id>`, `ewt games steam-launch-options <id> 'gamescope --display-index 0 -f -- %command%' --dry-run`, `ewt games steam-launch-options <id> 'gamescope --display-index 0 -f -- %command%' --yes` |
| Lutris config | `ewt lutris list`, `ewt lutris info <id>`, `ewt lutris edit <id> dxvk=false --dry-run`, `ewt lutris edit <id> wine_version=GE-Proton --yes` |
| Launcher config | `ewt launchers config`, `ewt launchers config --launcher bottles`, `ewt --json launchers config --id "Test Bottle"`, `ewt launchers launch lutris --dry-run`, `ewt launchers launch lutris` |
| Installer metadata | `ewt scripts inspect ~/installers/game.yml`, `ewt scripts inspect ~/scripts/game.pol`, `ewt scripts import ~/installers/game.yml --dry-run`, `ewt scripts import ~/installers/game.yml --yes` |
| Fixes | `ewt fixes scan`, `ewt fixes list`, `ewt fixes info <id>`, `ewt fixes edit <id>`, `ewt fixes review <id>`, `ewt fixes apply <id> --game <game-id>`, `ewt fixes suggest --prefix <id>`, `ewt fixes applied`, `ewt fixes revert` |
| Programs | `ewt programs scan <prefix-id>`, `ewt programs add <prefix-id> <program-id> --dry-run`, `ewt programs shortcut <prefix-id> <program-id> --dry-run` |
| Drives | `ewt drives list <prefix-id>`, `ewt drives add <prefix-id> D /path --dry-run`, `ewt drives remove <prefix-id> D --dry-run` |
| Backup | `ewt backup export <prefix-id> ~/backups/prefix.tar.gz --files --dry-run`, `ewt backup restore ~/backups/prefix.tar.gz --prefix <id> --dry-run` |
| Profiles | `ewt profiles list`, `ewt profiles save "Fast" --mangohud --fsr --sync-mode fsync`, `ewt profiles dry-run <id> --game <game-id>`, `ewt profiles apply <id> --game <game-id> --yes`, `ewt profiles export ~/config.json --dry-run`, `ewt profiles import ~/config.json --dry-run` |
| Known configs | `ewt known-configs list`, `ewt known-configs import <file> --dry-run`, `ewt known-configs import <file> --yes`, `ewt known-configs info <id>`, `ewt known-configs apply <id> --dry-run`, `ewt known-configs apply <id> --yes`, `ewt known-configs remove <id> --dry-run` |
| Config | `ewt config show`, `ewt config set preferences.gamemode true`, `ewt config edit`, `ewt config paths` |
| Other | `ewt launchers list`, `ewt minecraft list`, `ewt doctor`, `ewt gui`, `ewt --version` |

Writes through the config bridge — Steam Launch Options and compatibility mappings, Lutris edits, prefix drive mappings, performance profiles and known-config application — always show a preview first. In an interactive terminal you are prompted to confirm; in scripts pass `--yes` after reviewing the preview, or use `--dry-run` to print it without writing. Protontricks commands also preview and require confirmation. Some importers and ordinary metadata edits save directly; use `--dry-run` where the command offers it to inspect the plan first. Every confirmed bridge write to an existing file creates a timestamped `.ewt-*.bak` backup beside the original file. Prefix backups and exported config profiles go only to a location you choose outside the repository.

`ewt games desktop --all` creates one EloWineTool `.desktop` file per installed game and uses an absolute `ewt` path so icons work without a shell `PATH`. It checks XDG application directories for entries already created by the game's source (Steam app IDs, Lutris game IDs/URIs, Heroic, itch.io, Bottles, Minecraft launchers and Waydroid packages) and skips them. Existing EloWineTool entries are refreshed only when their command is stale, with a timestamped backup first. New files and refreshes are previewed and confirmed; use `ewt games desktop <id>` for a single game, or add `--dry-run` to inspect the plan without writing.

`ewt games add` supports `--exe`, `--rom`, `--apk`, `--runner`, `--steam-appid`, `--game-args`, `--workdir`, `--core`, `--notes` and `--protontricks`.

## GUI

`ewt gui` uses a Lutris-like shell: a header bar with **Add**, search and view controls, a grouped sidebar for primary navigation, a central page stack, and a bottom game detail bar. The gear menu in the top right groups less common actions such as known configs, doctor, fix history, portable config import/export and presentation toggles. The sidebar pages are:

- **Home** — a cover grid of clickable cover-and-title tiles. Double-click a tile to launch; right-click anywhere on the tile for **Launch**, **Edit configuration**, **Open game folder** and **Copy game ID**. Selecting a tile fills the bottom game bar, whose title has the same right-click menu. **Launch selected** and **Edit selected** remain available in the page toolbar. **Show only installed** is checked by default, is shared with the Games page and the header filter, and has a tooltip explaining that it hides not-installed metadata records.
- **Games** — **Add**, **Edit selected**, **Launch selected**, **Create desktop entry** and **Remove selected** act on the selected game; **Create desktop entries** previews and creates missing entries for the whole library. Both actions skip entries already provided by the source launcher; stale EloWineTool entries are backed up and refreshed to use an absolute command. The **Import games** menu contains every importer, including **Import owned Steam games...**, which opens a browser-assisted Web API key prompt and previews changes before saving metadata. **Show only installed** mirrors the Home filter; the **Status** column marks not-installed entries. The edit dialog shows only settings relevant to the runner and handoff, with tooltips on Steam app IDs, launch commands, UMU IDs, wrappers, Waydroid/Lepton fields, environment lines and controller notes. Hidden fields keep their stored values. Successful Steam imports refresh Home and Dependencies as well as Games. **Detect Minecraft** is the read-only counterpart of `ewt minecraft list`; it never adds library records.
- **Dependencies** — read-only inventory of Steam tools, runtimes and redistributables found in local app manifests, including Steamworks Common Redistributables. These apps are not games, are excluded from Home/Games even if an older import saved one as a game record, and cannot be launched or given desktop entries here. **Refresh dependencies** rescans local manifests; **Dependency details** shows the app ID, type, status and install path without changing Steam.
- **Launchers** — inventory of launcher apps/storefront clients, not individual games. **Refresh launchers**, **Launch launcher**, **Launcher details** and **Import games from launcher** are explicit about their scope; the Games page also offers the same importer. Native GOG Galaxy, Epic, EA App and Ubisoft Connect entries are marked **Metadata only** and cannot be launched here.
- **Runners** — installed and catalog entries, with **Show only installed** and **Show only recommended** filters that apply only to this page. **Runner details** replaces the generic **Details** label; **Check available** is a read-only upstream version check.
- **Prefixes** — the **Prefixes** sub-tab states that actions use the selected prefix. **Configure** covers Windows version/DLL overrides/renderer/audio/sync/DXVK/VKD3D/virtual desktop/environment with tooltips, and **Repair (wineboot -u)** names its side effect. **Verb browser**, **Enter verbs**, **Run EXE** and **Create prefix shortcut** have descriptive labels; **Templates**, **Health** (read-only diagnostics), **Programs**, **Drives** and **Backup** sub-tabs each explain which selection they use.
- **Config** — **Lutris** explains preview/backup behavior and uses **Refresh config views**, **Lutris details** and **Edit Lutris config**. **Launcher config** and **Installer metadata** are read-only, and the installer action is **Inspect installer file**. **Known configs** imports path-free `elowinetool-known-config` files, shows local matches, and applies them through the same preview/backup/confirm bridge as the CLI; importing is inert. **Profiles** explains that **Apply to selected game** and **Apply to selected prefix** use the current selections on those tabs, while **Apply globally** changes defaults.
- **Fixes** — curated fix recipes and application history. **Apply fix** shows a dry-run preview and asks for confirmation, **Review & enable** clearly enables a recipe, and **Suggest fixes for selection** is advisory only. **Applied history** shows the read-only application log from `ewt fixes applied`, and **Open fixes folder** opens the configured fixes directory in the file manager.
- **Settings** — global paths and preferences with field tooltips, **Go to Games for imports**, **Edit/Sync Steam Launch Options**, portable config **Export/Import**, **Run doctor** and **Check & install update**. The doctor button is read-only; the update button explains that it downloads and reinstalls code after confirmation.

Steam must be fully exited before editing or syncing Launch Options; otherwise Steam can overwrite them when it closes. Lutris config edits and Steam writes show a diff and create a timestamped backup before they touch the original file. Complex controls across the GUI use hover tooltips and short hints so their side effects and selection scope are visible without leaving the page. The header search filters the Home cover grid and Games list by name, runner and source; the view button switches between those two library views.

### Roadmap slots

All Tier 1–3 features are implemented as live controls; no labelled, inert reservation slots remain. Controller profile metadata lives in the game edit dialog, installer inspection lives in **Config → Installer metadata**, and availability checks live in **Runners → Check available**.

The scope-approved versions of Lutris install scripts, PlayOnLinux installers and runner updaters are metadata-only: they inspect or import notes, never execute scripts, download payloads, install software, or change launcher/runner-owned files. Actual installers and runner downloaders still require a separate, explicitly approved design.

### Prefix templates and arbitrary EXEs

Prefix templates capture architecture, runner, and the same config fields as **Configure**, with an optional saved verb set. Applying a template updates only those metadata fields; pending winetricks verbs are listed but never installed by that action — use the Verb browser to install them with its existing dry-run/confirm flow. Cloning creates a fresh metadata record whose prefix directory is created on first use; no prefix files are copied. Both operations refuse Steam- and Lutris-owned prefixes.

**Run EXE** and **Create prefix shortcut** in the Prefixes toolbar work only on EloWineTool-managed prefixes with a Wine or Proton runner. Running an EXE shows the exact command before asking for confirmation and logs output like a normal game launch. Prefix shortcuts call `ewt prefixes run` so they inherit the same prefix, runner, and environment; they are separate from a game desktop entry. Use `--args=--flag` on the CLI when arguments start with a dash.

### Protontricks

For Proton games with a Steam app ID, the game editor offers a **Launch with Protontricks** option and a **Protontricks verbs** field with an **Apply verbs** button. Normal launch then uses `protontricks-launch --appid <id> <exe>` instead of calling Proton directly; Steam handoff and launcher handoff are mutually exclusive with it. The CLI provides the same actions through `ewt protontricks verbs` and `ewt protontricks launch`. All three preview the exact command and require confirmation before doing anything.

Protontricks is not bundled or installed by EloWineTool. It is used only when `protontricks`/`protontricks-launch` are already available on the host; verb downloads and installs remain the user's explicit action inside the confirmed Winetricks flow.

### Prefix health

`ewt prefixes health <id>` (and the **Health** sub-tab) checks the prefix directory, `drive_c`, architecture, configured runner, Gecko/Mono hints, DLL overrides, prefix environment, drive mappings and broken EloWineTool shortcuts. It is strictly read-only: no files are created, no configuration is written, and no repairs are performed. Missing Gecko/Mono is reported as a hint only, since Wine can also use system packages.

### Programs, drives and backups

`ewt programs scan <prefix-id>` (and the **Programs** sub-tab) lists programs found in Wine registry uninstall keys and in `Program Files` folders. **Add as game** creates a normal EloWineTool game entry and **Create shortcut** creates a desktop shortcut. Both require confirmation; scanning alone never changes a prefix.

`ewt drives list <prefix-id>` shows `dosdevices` mappings. `add` and `remove` are limited to EloWineTool-managed prefixes, reject `C:`, require an existing target, show a preview and write a timestamped backup of the previous symlink before changing it.

`ewt backup export <prefix-id> <target>` writes a `.tar.gz` archive to a location you choose outside the repository. Metadata is always included; `--files` adds prefix files for managed prefixes only. `ewt backup restore <archive>` validates archive members for path traversal, moves the existing prefix directory to a timestamped `.bak` sibling, and backs up the library state before restoring.

### Profiles, portability and suggestions

`ewt profiles save "Fast" --mangohud --fsr --sync-mode fsync` stores a preset in settings. A preset can be previewed with `ewt profiles dry-run <id>`, applied to a game, a prefix or global preferences with `ewt profiles apply <id>`, and removed with `ewt profiles remove <id>`. Presets reuse the existing wrapper and environment fields rather than adding a new launch path.

`ewt profiles export <target>` writes a portable JSON profile of games, prefixes, verb sets, templates and preferences. Personal paths and credential-like fields are scrubbed, and exports are refused inside the repository. `ewt profiles import <source>` is additive: existing records keep their IDs, preferences are untouched, and the library state is backed up first.

Known configs are a second portable format for shareable launcher fixes. `elowinetool-known-config` v1 files use a generic `launcher`, `match` and `settings` shape; adapters exist for Lutris and Steam compatibility-tool mappings. Imports refuse secrets, absolute paths and unknown fields, store only inert metadata and back up the library state when one exists. Match groups are combined with AND logic, while entries inside each group are alternatives; names are compared exactly, ignoring case only. Lutris supports `match.names`, `match.slugs`, `match.runners` and settings `wine_version`, `dxvk`, `vkd3d`, `fsync`, `esync`, `env`; Steam supports `match.names`, `match.appids` and the `compat_tool` setting. For Lutris, specified `env` keys are merged into the target runner-options section so unrelated variables are preserved. Both `ewt known-configs info <id>` and `ewt known-configs apply <id>` resolve local files; only `import` is inert. Applying reuses the config bridge, so every matched file is previewed, backed up and confirmed before it changes; Steam mappings are applied only after Steam has fully exited. Both interfaces expose the same workflow: the CLI uses `known-configs list/import/info/apply/remove`, while the GUI uses **Config → Known configs**. Use `ewt known-configs info <id>` or **Known config details** for a read-only match summary, and `ewt known-configs apply <id> --dry-run` or the GUI confirmation dialog to inspect the exact local diff before writing.

`ewt fixes suggest --prefix <id>` (or **Fixes → Suggest fixes for selection** in the GUI) offers advisory verbs and fixes based on the current game or prefix selection and local metadata. It never installs anything; use the existing verb and fix flows, which keep their dry-run and confirmation steps, to act on a suggestion.

In the game edit dialog, wrapper selectors use **Use global setting**, **Always on** and **Never**. **Use global setting** removes that game's override; **Always on** forces Gamescope even on a handoff. Steam games still need EloWineTool's Gamescope prefix in Steam's own Launch Options, because Steam launches its own process.

`ewt games edit` accepts typed values: `launch_via_steam=false` is stored as a boolean, `env` and `wrappers` require JSON objects, `launch_command` accepts a JSON string list or a shell command, and `controller` accepts a JSON object such as `{"backend":"steam-input","notes":"Use community profile"}` or a plain string treated as notes.

## Runner catalog

The bundled catalog lives in `src/elowinetool/runner_catalog.json`. It is generated from locally cached Bottles component data plus public upstream release tags and is read at startup. EloWineTool fetches release metadata only when you explicitly run `ewt runners available` or click **Runners → Check available**; it never downloads release archives during normal use.

- Installed versions are selectable.
- Catalog-only versions are shown as `uninstalled` and cannot be used until installed externally.
- `ewt runners available --offline` compares installed runners to the bundled catalog without any network access.
- The online check reports Wine, GE-Proton and Wine-GE metadata from curated official sources. Wine-GE entries are historical because the upstream project is archived and no longer publishes new builds. One offline source does not fail the whole check, and nothing is written, downloaded, installed or removed.
- **Show only recommended** keeps one sensible current build per family and hides older/nightly/RC/TKG builds. Steam's rolling Proton channels are kept as distinct current channels, and Proton CachyOS, Proton EM and DW Proton are separate families.

Maintainers can regenerate the catalog with:

```sh
python3 tools/generate_runner_catalog.py
```

## Steam games

Steam import records native Linux executables and Windows executables. For Windows games:

- A lone `.exe` in a nested folder is found too, for example `RPG_RT.exe` inside a game subfolder.
- If Steam has `compatdata/<appid>`, that prefix is linked so existing Proton settings are preserved.
- Ambiguous installs with several nested executables remain on the plain Steam handoff.

Imported Steam games are **always launched through Steam** by app ID. The runner, prefix and target shown in EloWineTool are reference metadata describing what Steam will use.

Steam tools, runtimes and redistributables — including Steamworks Common Redistributables — are dependencies, not games. They are excluded from Home and Games, including records saved by older imports, and listed read-only under **Dependencies** in the GUI or `ewt steam-dependencies` in the CLI.

```sh
ewt games import-steam
ewt games launch <steam-game-id> --dry-run
# <steam-path> steam://rungameid/<appid>
```

### Owned but not installed games

Steam does not expose a personal OAuth flow for Web API keys, and the Steam client does not provide a reusable key for other apps. To list your full owned library, open <https://steamcommunity.com/dev/apikey> in your browser, sign in, request a key, and paste it into EloWineTool. The key is sent only to `api.steampowered.com` as an `x-webapi-key` header; it is masked in the GUI, never written to disk, and never logged. The SteamID64 is suggested from local `loginusers.vdf` data when available, or you can enter it manually.

```sh
# Set EWT_STEAM_API_KEY first so the key is not placed in command arguments.
# This opens a preview only; nothing is saved.
ewt games import-steam-owned --steam-id 76561198000000000
# After reviewing the preview:
ewt games import-steam-owned --yes
ewt games list --installed-only
```

The import creates inert Steam metadata records, marking entries with no local `appmanifest` as **Not installed**. It never installs, downloads, or changes anything in Steam; not-installed records cannot be launched until Steam installs them and local library metadata is refreshed. Valve's `GetOwnedGames` endpoint requires game details to be publicly visible; free or family-shared titles may depend on API flags and privacy settings.

Game arguments are forwarded with `steam -applaunch <appid> <args>` when set. Put Gamescope in Steam's own per-game Launch Options, not in EloWineTool's process wrapper:

```sh
ewt games steam-launch-options <id>
ewt games steam-launch-options <id> 'gamescope --display-index 0 -f -- %command%'
```

## Launchers

The **Launchers** page is an inventory plus read-only config views; launcher apps are never imported as games, and individual games such as Need for Speed Unbound are not listed there. Use **Add → Import launcher games** or **Games → Import games → Import launcher games** (or `ewt games import-launchers lutris`) to put them in **Games**. Detection covers Steam, Lutris, Bottles, Heroic, itch.io, the Minecraft Launcher and BedrockOnLinux, plus storefront clients installed through Lutris such as EA App, Battle.net, Epic Games Store, GOG Galaxy, Ubisoft Connect, Origin, Rockstar Games Launcher and Riot Client.

```sh
ewt launchers list
ewt --json launchers list
ewt launchers config --launcher lutris
ewt launchers launch lutris --dry-run
ewt launchers launch lutris
```

Bottles/Heroic/itch imports map to the underlying runner. Lutris games are handed back to Lutris with `lutris:rungameid/<id>` or `lutris:rungame/<slug>`. No duplicate EloWineTool prefix is created for those games. Service games that have no local executable are still imported when Lutris provides a game ID, and games sharing one storefront launcher executable stay separate when their Lutris IDs differ. The **Config** page can inspect a Lutris game's Wine/Proton version, prefix, environment and DXVK/VKD3D/FSync/ESync settings, and edit them with a preview, backup and confirmation. Games still launch through Lutris with whatever configuration is present at launch time.

Native GOG Galaxy, Epic Games Launcher, EA App and Ubisoft Connect installs are detected as **Metadata only** entries. They are inventory sources, not runners: EloWineTool never launches them, never imports games from them directly, and leaves game management to the storefront itself. Lutris-owned copies keep their existing Lutris handoff entry instead of appearing twice. `ewt launchers launch <id>` mirrors the GUI's **Launch launcher** action, refuses metadata-only entries, and supports `--dry-run` to preview the launch command without starting it.

### Installer metadata (read-only)

`ewt scripts` inspects explicitly supplied local files. Lutris YAML is parsed with `yaml.safe_load`; PlayOnLinux `.pol` files are parsed as text only. No script is sourced, executed, downloaded, extracted, or allowed to create a prefix or game install.

```sh
ewt scripts inspect ~/installers/game.yml
ewt scripts inspect ~/scripts/game.pol
ewt scripts import ~/installers/game.yml --dry-run
ewt scripts import ~/installers/game.yml --yes
```

`inspect` prints the parsed metadata and risk flags. `import` first shows a preview; only `--yes` saves an inert game record whose notes contain the metadata. Those records are marked `metadata_only`: they cannot be launched, and EloWineTool never turns installer directives into commands. The GUI equivalent is **Config → Installer metadata → Inspect installer file**.

### Controller handoff

The game editor's **Controller profile** fields store advisory metadata: a profile name/id, a backend hint (`steam-input`, `gamescope` or `manual`) and notes. They do not change argv, environment variables or Steam config. Steam Input profiles are configured in Steam, and Gamescope is still controlled by the existing per-game Gamescope wrapper and `gamescope_args`. `ewt games controller <id>` prints a read-only summary of the metadata plus the current expected Steam Launch Options.

## Minecraft

`ewt minecraft list` reports what is installed; it never downloads a launcher, version or APK.

Detected sources:

- Java Edition from `~/.minecraft/versions` and the official launcher.
- Modded Java instances from Prism, MultiMC and PolyMC (`mmc-pack.json` / `instance.cfg`).
- Bedrock on Linux from BedrockOnLinux settings and `games/<edition>/<version>` folders.
- mcpelauncher commands, Flatpak builds and Bedrock APKs.
- Windows Bedrock (`Minecraft.Windows.exe`) inside Wine/Bottles/Steam prefixes.

```sh
ewt minecraft list
ewt games import-minecraft
```

The GUI's **Games → Detect Minecraft** button is the read-only equivalent of `ewt minecraft list`; it reports detected editions without importing them.

Add non-standard locations with:

```sh
ewt config set extra_minecraft_paths '["/path/to/minecraft"]'
ewt config set extra_apk_paths '["/path/to/apks"]'
```

Java imports launch the existing launcher; the game notes tell you which version to select. When a distribution ships `minecraft-launcher.sh` alongside the raw binary, EWT prefers that wrapper because the system desktop entry uses it to clear stale `webcache2/CEF_VERSION` data. BedrockOnLinux entries call `bedrock-on-linux play` so its bundled Proton/prefix is used.

## Android apps

Import APKs from folders:

```sh
ewt games import-apks ~/Downloads ~/Games/Android
```

EloWineTool reads the package ID from each APK. On x86_64, **Waydroid** is the practical runner; arm64-v8a-only apps need an ARM translation layer such as `libndk`. EloWineTool starts the Waydroid session when needed.

Lepton remains in the catalog for aarch64 hosts only. It is not used as an emulation layer on x86_64.

If no downloaded cover exists, EloWineTool can compose a cover from the APK's splash background and logo.

## ROMs and emulators

```sh
ewt games import-roms ~/ROMs
ewt config set extra_rom_paths '["/path/to/roms"]'
```

Common ROM extensions are mapped to RetroArch cores. Standalone runners are used for Dolphin, PPSSPP, ScummVM, DOSBox, Ruffle (Flash) and local HTML/Unity games. Review guessed cores and `workdir`/`args` after import, especially for DOS games.

## Fix recipes

EloWineTool ships curated recipes for general-purpose Windows game fixes. No third-party DLLs, installers, archives or license files are included in this repository. Put the upstream packages you have obtained yourself in the configured fixes directory under these exact folder names. By default this is `~/.local/share/elowinetool/fixes` (or `$XDG_DATA_HOME/elowinetool/fixes`):

| Folder | Fix | Where to find it |
| --- | --- | --- |
| `dgVoodoo` | DirectX/Glide wrapper for older games | <http://dege.fw.hu/dgVoodoo2/> |
| `DSOAL` | DirectSound3D to OpenAL Soft wrapper | <http://satsun.org/audio/> |
| `GLDirect` | `opengl32.dll` wrapper for old OpenGL games | Legacy GLDirect distribution |
| `MesaforWin` | Software OpenGL fallback | <http://mesa.fdossena.com/> |
| `RPGMaker Installers` | RPG Maker RTP runtimes | Official RPG Maker installer distributions |
| `XNA Installer` | XNA Game Studio 4.0 runtime | Microsoft XNA Game Studio 4.0 Refresh installer |

Then scan and list the available recipes:

```sh
ewt config set fixes_dir /path/to/your/fixes
ewt fixes scan
ewt fixes list
```

Only those curated folders are turned into recipes; other folders in the fixes directory are ignored. Built-in definitions are refreshed on each scan. A scan preserves an existing review/enabled state while the effective actions are unchanged; pass `--force` to reset curated recipes to their published defaults. Hand-written recipes with `origin: "custom"` are never overwritten by a scan.

The curated recipes use these actions:

| Action | Meaning |
| --- | --- |
| `copy` | Copy a DLL/config into the game directory |
| `install` | Run an `.exe` installer in the prefix |

Custom recipes may additionally use `reg`, `batch` and `note` actions.

Safety rules:

- Nothing runs automatically; you choose the fix, target game/prefix and runner.
- Recipes containing installers or batch files start disabled until reviewed. Of the curated fixes, the RPG Maker and XNA installers start disabled.
- `copy` actions back up overwritten files; `ewt fixes revert` restores them.
- Registry/install/batch actions cannot be automatically uninstalled.

Placeholders for destinations: `{game_dir}`, `{exe_dir}`, `{prefix}`, `{drive_c}`, `{windows}`, `{system32}`, `{syswow64}`, `{fix_dir}`, `{game_id}`.

## Running games

Launch commands are built per runner:

- Wine family: `WINEPREFIX=... <runner> <exe> <args>`
- Proton/GE-Proton: `STEAM_COMPAT_DATA_PATH=... <proton> run <exe> <args>`
- Steam tools: Luxtorpeda/SteamTinkerLaunch compatibility-tool commands
- Waydroid: `waydroid app launch <package-id>`
- RetroArch: `retroarch -L <core.so> <rom>`
- Standalone emulators: Dolphin/PPSSPP/ScummVM/DOSBox/Ruffle commands
- Web games: `chromium --app=file:///path/to/game.htm`
- Steam: `steam steam://rungameid/<appid>` (or `-applaunch` with arguments)
- Native Linux: `<executable> <args>`

Always inspect first with:

```sh
ewt games launch <id> --dry-run
```

`--no-wait` detaches the game and records its PID under the cache directory. Logs are written under the data directory.

### Wrappers

Enable globally in Settings/config or per game in the game edit dialog. The same settings are available from the CLI with `wrappers`/`gamescope_args` JSON:

```sh
ewt config set preferences.gamemode true
ewt config set preferences.gamescope true
ewt config set preferences.gamescope_args "--display-index 0 -f --"
```

- **Gamescope** is off by default on a fresh install. Steam-style strings such as `gamescope --display-index 0 -f -- %command%` are accepted.
- Steam, Waydroid and launcher handoffs skip EloWineTool's Gamescope wrapper by default because their own session owns the window. Set `wrappers={"gamescope": true}` on a game to force it, or use Steam Launch Options for Steam games.
- `wrappers={"gamescope": false}` opts a game out.
- Game-level `env` overrides are layered on top of runner defaults and Lutris handoffs.

## Prefixes

```sh
ewt prefixes list
ewt prefixes create "My Game prefix" --runner wine-system --arch win64
ewt prefixes config my-game-prefix
ewt prefixes config my-game-prefix windows_version=win10 dxvk=true 'dll_overrides=d3d9=n,b'
ewt prefixes winecfg my-game-prefix
ewt prefixes regedit my-game-prefix
ewt prefixes winetricks my-game-prefix vcrun2022 corefonts --dry-run
ewt prefixes repair my-game-prefix
ewt prefixes delete my-game-prefix
ewt verbs list --search d3dx9
ewt verbs save "DX 9" d3dx9 dxvk
ewt verbs apply my-game-prefix --set dx-9
```

A lightweight prefix record is created on first launch for Wine/Proton games. `prefixes create` additionally runs `wineboot -u` immediately. Explicit prefixes default to `$XDG_DATA_HOME/elowinetool/prefixes`.

`prefixes config` stores Windows version, DLL overrides, renderer, audio, sync mode, DXVK/VKD3D toggles, virtual desktop, environment variables and notes in the prefix record. Those settings are applied to EloWineTool-managed Wine/Proton launches; Windows version and DXVK/VKD3D can also be turned into winetricks verbs from the **Verb browser**. No verb payloads are bundled with EloWineTool.

Steam and Lutris handoffs keep using their own prefixes; EloWineTool does not replace them. Lutris-owned prefixes can be edited through the Lutris config bridge rather than copied into the local library.

## Configuration and data locations

EloWineTool follows the XDG base directories. Run `ewt config paths` to see the resolved paths on your machine.

| Content | Default location |
| --- | --- |
| Settings | `~/.config/elowinetool/settings.json` |
| Game/prefix state | `~/.local/share/elowinetool/state.json` |
| Fix recipes | `~/.config/elowinetool/recipes/*.json` |
| Prefix records | `~/.local/share/elowinetool/prefixes/` |
| Logs | `~/.local/share/elowinetool/logs/` |
| PID/cache files | `~/.local/share/elowinetool/cache/` |
| Cached cover art | `~/.local/share/elowinetool/covers/` |
| Desktop entries | `~/.local/share/applications/` |

Set paths with `ewt config set <key> <value>`, for example:

```sh
ewt config set prefixes_dir /mnt/games/prefixes
ewt config set extra_proton_paths '["/opt/steam/compatibilitytools.d"]'
ewt config set extra_wine_paths '["/opt/wine-custom"]'
ewt config set preferences.wine_debug "-all"
```

`XDG_CONFIG_HOME` and `XDG_DATA_HOME` override the defaults above. Older releases used the misspelled directory name `elowiinetool`; on first run EloWineTool automatically merges those folders into the corrected `elowinetool` names. Files that would overwrite an existing file are left in place for manual review rather than being silently replaced.

**The project files do not contain your game library or launcher state.** Game lists, prefixes, logs, Steam configuration, account IDs and cached covers live in your own config/data directories, outside the source tree. A local checkout's `.git/config` may still contain the remote URL you configured for that checkout.

## Cover art and privacy

Cover lookup order:

1. Explicit `cover`/`cover_path` on the game.
2. Locally cached cover.
3. Local Steam library cache.
4. Lutris/EA App pack art, Heroic images and art beside the executable.
5. APK splash artwork extracted locally (with a failure marker to avoid repeats).
6. Steam CDN (cached locally on first use).
7. Minecraft front box art from TheGamesDB.

Cover lookup uses the network only for Steam CDN and TheGamesDB artwork. Other explicit commands may also use the network: update checks, runner availability checks and the optional Steam owned-games metadata import. There is no telemetry or account/password storage. If a cover download fails, a marker prevents repeated attempts for 24 hours.

## Troubleshooting

Start with:

```sh
ewt doctor
ewt config paths
ewt games launch <id> --dry-run
```

**Settings → Run doctor** shows the same read-only report inside the GUI.

| Symptom | What to check |
| --- | --- |
| `ewt` not found | Run `pipx ensurepath`, restart the shell, or use `./bin/ewt`. |
| GUI will not start | Install GTK 3 + PyGObject; check `ewt doctor`. |
| Runner missing | Install it externally, then run `ewt runners refresh`. |
| Game command looks wrong | Use `--dry-run`; check `exe`, `workdir`, `args` and runner ID with `ewt games info <id>`. |
| Steam Launch Options did not save | Fully exit Steam first; Steam rewrites config on shutdown. |
| Steam game does not use Gamescope | Gamescope must be set in Steam's own per-game Launch Options. |
| Waydroid app will not launch | Check `waydroid-container.service` and ARM translation (`libndk`) for arm64 apps. |
| No cover art | Check `~/.local/share/elowinetool/covers/` and network access; remove a `.missing` marker to retry. |

## Known limitations

- EloWineTool is a launcher, not an installer. Catalog-only runners are metadata.
- Fix recipes are conservative; installer/batch actions require review and registry/install actions have no automatic uninstall.
- Local game state is JSON, not a replacement for Steam/GOG libraries.
- Launcher import needs the games already installed by Bottles/Heroic/itch/Lutris.
- Lutris config edits rewrite the YAML file, so comments in that file are not preserved; the original is backed up first.
- Winetricks verb downloads are performed by the installed `winetricks` tool; EloWineTool supplies verbs and a prefix but bundles no payloads.
- ROM import guesses cores; review PS2, `.bin`/`.cue` and DOS entries manually.
- Lepton is aarch64-only and is not used as emulation on x86_64.
- Waydroid needs its container service; ARM-only APKs need an ARM translation layer.
- Steam-side tool choices for Luxtorpeda/SteamTinkerLaunch still have to be made in Steam when using them as Steam Play tools.
- Availability checks are advisory metadata only: they do not download, install, update or remove runners, and an offline source is reported rather than failing the whole check.
- Installer inspection accepts explicit local paths only; no remote script sources, payload downloads or script execution are supported.
- Controller profiles are notes for tools you configure yourself; EloWineTool does not create or edit Steam Input VDFs.

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md) for scope guardrails, safety invariants,
architecture notes, parity rules, validation commands and continuation state.

```sh
make test                                  # unittest suite
python3 -m compileall -q src tests tools   # syntax check
python3 -m pyflakes src tests              # lint
git diff --check                           # whitespace check
make install                               # reinstall via pipx and run doctor
make doctor                                # same checks as ewt doctor, from source
make clean                                 # remove caches/egg-info
```

The bundled catalog is generated by `tools/generate_runner_catalog.py`; normal users do not need to run it.

## Project layout

```text
.gitignore                         generated files to ignore
AGENTS.md                          short pointer for coding agents
DEVELOPMENT.md                     contributor/agent development handbook
LICENSE                            MIT license
Makefile                           install/test/doctor/desktop helpers
bin/ewt                            source-tree entry point
share/applications/                freedesktop menu entry
share/icons/hicolor/scalable/apps  application icon
src/elowinetool/
  cli.py                           argparse CLI
  gui.py                           GTK 3 interface
  discovery.py                     runner/tool/core discovery
  catalog.py                       bundled version catalog
  runner_availability.py           read-only upstream release metadata checks
  installer_metadata.py            read-only Lutris/PlayOnLinux script inspection
  runner_catalog.json              generated catalog of known runner versions
  covers.py                        cover lookup, download and APK splash extraction
  launcher.py                      command construction + wrappers
  launcher_config.py               read-only launcher config views
  config_bridge.py                 preview/backup/confirm config writes
  lutris_config.py                 Lutris config inspector/editor
  known_configs.py                 path-free known config import/application
  prefixes.py                      prefix lifecycle
  prefix_fields.py                 prefix settings fields
  steam_config.py                  backed-up Steam Launch Options edits
  steam_compat.py                  backed-up Steam Proton mapping edits
  steam_dependencies.py            read-only Steam tool/runtime inventory
  winetricks.py                    verb browser and saved verb sets
  fix_catalog.py                   curated fix definitions
  fixes.py                         recipe refresh/application
  games.py                         import/scan/library helpers
  launchers.py                     Bottles/Heroic/itch/Lutris metadata import
  minecraft.py                     Java/Bedrock detection
  models.py                        runner and catalog models
  settings.py                      persistent settings
  store.py                         local JSON state
  updater.py                       GitHub update download/application
  paths.py                         XDG path resolution
  utils.py                         Steam VDF, APK and general helpers
tests/                             unittest suite
tools/generate_runner_catalog.py   regenerate the bundled catalog
```

## License

MIT. See [LICENSE](LICENSE).
