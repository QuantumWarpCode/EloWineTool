# EloWineTool development handbook

This is the tracked, canonical guide for contributors and coding agents. `README.md`
is user-facing; `PLAN.md` is a local, Git-ignored scratchpad and is not a source of
truth. If behavior or layout changes, update both this file and `README.md`.

## Scope and approval rules

- Work only in the `EloWineTool` and `EloWineToolConfigs` repositories.
- **Ask before committing or pushing. Never push without explicit approval.**
- Do not modify the Windows disk. Treat the mounted Windows `Fixes` tree as a
  read-only reference only.
- Do not install games, runners or software, and do not bundle third-party fix
  files, DLLs, installers, archives, archive contents, licenses, secrets or
  personal paths.
- Keep the version at `0.4.0` unless the user explicitly asks to bump it. Release
  `v0.4.0` is already published.
- Do not import Minecraft into the real library unless explicitly requested;
  detection is read-only.
- Do not recommit the already-pushed parity or UI redesign work. Check `git log`
  before assuming a gap still exists.

## Safety invariants

These are product rules, not optional polish. Preserve them in CLI and GUI work.

- Lutris games launch through Lutris, using their existing Lutris configuration.
  EloWineTool does not duplicate or rewrite the Lutris handoff.
- Steam games launch through Steam. Launcher apps are metadata/config sources,
  not runners, and are never imported as games.
- Native GOG Galaxy, Epic, EA App and Ubisoft Connect entries are metadata-only.
- Every real external config write must show a preview, create a timestamped
  backup, and require explicit confirmation. The shared config bridge owns this
  flow; do not bypass it.
- Steam must be fully exited before Steam Launch Options or compatibility mapping
  edits.
- Prefix backups go only to a user-chosen location outside the repository.
  Restore only targets EloWineTool-managed prefixes.
- `ewt profiles apply` requires explicit `--yes`; previews use
  `ewt profiles dry-run <id>`.
- Protontricks is discovered but never bundled or installed. Verbs and launch
  actions require preview/confirmation and cannot be combined with Steam or
  launcher handoff.
- Health dashboards, doctor reports, fix suggestions, applied-fix history and
  Minecraft detection are strictly read-only.
- Shared known configs must contain no paths, credentials, secrets, account
  names or machine-specific values. Importing a known config is inert; applying
  one reuses preview/backup/confirm.
- Hidden fields in the game editor must keep their stored values. `_game_dialog()`
  collects every widget regardless of visibility; do not skip hidden widgets.
- Documentation hygiene is enforced by
  `test_docs_have_no_private_paths_or_placeholder_remote`: tracked docs must not
  contain a user's home path, the Windows mount marker, placeholder remote URLs
  or credential-shaped tokens.

## Repositories

- `EloWineTool` — this repository: CLI, GTK GUI, catalogs, tests and docs.
- `EloWineToolConfigs` — companion repository of shareable, path-free known
  configs. Its README documents the CLI and GUI known-config workflow. Keep both
  interfaces in parity; neither README should describe known configs as CLI-only.

At the last documented state, `main` contained:

- `d111bf5` — CLI/GUI parity for runner filters, launcher launch and read-only tools.
- `cfb1797` — companion-repo documentation for the GUI known-config workflow.
- `19dd73a` — Lutris-like GUI shell and per-game context menus.

Verify with `git log` before continuing.

## Architecture map

### Entry points and shared logic

- `bin/ewt` runs the source tree directly; prefer it while iterating.
- `src/elowinetool/cli.py` owns `argparse` and `Context`. Shared doctor helpers
  (`build_doctor_report`, `describe_doctor_report`) live here and are reused by
  the GUI.
- `src/elowinetool/catalog.py` owns `filter_runners()`; keep CLI
  `runners list --recommended-only` and GUI runner filters on this shared helper.
- `src/elowinetool/config_bridge.py` owns preview/backup/apply for external
  config writes.
- `src/elowinetool/game_editor.py` and `game_fields.py` decide which game fields
  are relevant and preserve hidden values.
- `src/elowinetool/known_configs.py` validates path-free config files.
- `src/elowinetool/updater.py` uses the GitHub `releases/latest` API and release
  tarball. Self-update is a GUI action by decision; there is deliberately no CLI
  update command.

### GUI shell (`src/elowinetool/gui.py`)

The GUI is a Lutris-like shell, not the old nine-tab notebook:

- `Gtk.HeaderBar` with left Add/import menu, centered search plus installed
  filter, right view toggle, and a gear `GtkMenuButton` using
  `preferences-system-symbolic`.
- Grouped `Gtk.ListBox` sidebar is the only primary navigation. It drives a
  central `Gtk.Stack` with nine pages: Home, Games, Dependencies, Launchers,
  Runners, Prefixes, Config, Fixes, Settings.
- Nested notebooks remain only inside Prefixes and Config subpanels.
- Home uses a `Gtk.FlowBox` of cover-and-title tiles. Each tile is an
  `Gtk.EventBox` wrapping the image and label so the **whole box** is
  right-clickable. Its menu contains Launch, Edit configuration, Open game
  folder and Copy game ID.
- The same game menu is available from the Games `Gtk.TreeView` right-click and
  the bottom game-bar title right-click.
- The header search filters Home and Games by name, source, kind, runner ID and
  notes. The header installed filter stays synchronized with Home and Games.
- Required filters remain visible: **Show only installed** on Home/Games and the
  header, and **Show only installed** / **Show only recommended** on Runners.
  Do not hide them solely in the gear menu.
- The gear menu holds less common actions: presentation toggles, imports,
  known configs, doctor, fix history, portable config import/export and update.

Important GUI landmines:

- The old `selected()` implementation called `Gtk.TreeSelection.get_selected()`
  on a non-`TreeView`. Do not reintroduce that. Home selection comes from
  `Gtk.FlowBox.get_selected_children()` or the clicked tile's `game_id`.
- `game_row()` returns a seven-column row. Tests and views depend on that shape.
- Fake-app tests use `SimpleNamespace` with attributes such as `games_store`,
  `home_store`, `games_installed_filter`, `home_installed_filter` and
  `dependencies_store`. Keep those names stable.
- `HELP` and `GAME_FIELD_HELP` keys must cover every lookup in the GUI; a missing
  key raises at startup.
- Gdk button events expose `event.button.button` in PyGObject, while test doubles
  often use a plain integer. Use `_event_button()` when reading button numbers.

## CLI/GUI parity

Parity is a product requirement, not a cleanup task. When adding a capability,
expose it in both interfaces unless the user explicitly decides otherwise.

Current shared surfaces include:

- `ewt runners list --recommended-only` and the GUI runner filter.
- `ewt launchers launch <id> [--dry-run]` and the GUI **Launch launcher** action.
- `ewt doctor` and **Settings → Run doctor** / gear **Run doctor**.
- Known configs in both CLI (`known-configs list/import/info/apply/remove`) and
  GUI (**Config → Known configs** plus gear shortcuts).
- Protontricks verbs/launch previews from both interfaces.

## Validation workflow

Run these after meaningful edits, before asking to commit:

```sh
make test
python3 -m compileall -q src tests tools
python3 -m pyflakes src tests
git diff --check
make install
ewt doctor
```

`make install` uses `pipx install --system-site-packages --force`, refreshes the
desktop entry and icon outside the repository, and runs `ewt doctor`. Run it even
for GUI-only changes so the installed command matches the source tree.

Additional smoke checks that have caught real regressions:

```sh
# All CLI help paths: expect 111 paths, 0 failures.
PYTHONPATH=src python3 - <<'PY'
import contextlib, io
from elowinetool.cli import build_parser
parser = build_parser()
paths, queue = [], [(parser, ())]
while queue:
    current, prefix = queue.pop(0)
    for action in current._actions:
        if action.__class__.__name__ == "_SubParsersAction":
            for name, sub in action.choices.items():
                tokens = prefix + (name,)
                paths.append(" ".join(tokens))
                queue.append((sub, tokens))
failures = []
for path in paths:
    args = path.split() + ["--help"] if path else ["--help"]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            parser.parse_args(args)
    except SystemExit as exc:
        if exc.code != 0:
            failures.append((path, exc.code))
print(f"paths: {len(paths)} failures: {len(failures)}")
PY
```

```sh
# Headless GUI smoke, using throwaway XDG dirs so the real library is untouched.
tmp=$(mktemp -d)
XDG_CONFIG_HOME="$tmp/config" XDG_DATA_HOME="$tmp/data" \
  xvfb-run -a env PYTHONPATH=src python3 - <<'PY'
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk
Gtk.init([])
from elowinetool.gui import App
app = App()
app.show_all()
while Gtk.events_pending():
    Gtk.main_iteration()
print(len(app.stack.get_children()), sorted(app.sidebar_rows))
app.window.hide()
PY
```

## Documentation responsibilities

- `README.md` — installation, user workflows, CLI overview, GUI behavior,
  privacy and troubleshooting.
- `DEVELOPMENT.md` — this file: scope, safety, architecture, parity rules,
  validation and continuation state.
- `EloWineToolConfigs/README.md` — shared known-config format and workflow.
- `PLAN.md` — local ignored scratchpad only; do not rely on it as documentation.

When a design decision changes a safety invariant, navigation model, validation
command or repository boundary, update this file in the same change.
