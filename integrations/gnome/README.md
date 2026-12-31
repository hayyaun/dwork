# Dwork Workspaces for GNOME Shell

Dwork in the GNOME top panel: list and search registered development projects,
inspect their current status, open their folders, and start, switch or stop
named workspaces. The extension uses GNOME Shell's native panel and submenu
controls. It does not require Noctalia, Shipyard or Docker Desktop.

**Availability:** installable source preview, not published on the GNOME
Extensions website. The ESModule extension targets the GNOME Shell 45–51
API family; real Shell compatibility and terminal-launch behavior still need
native testing for each version before claiming support in a public listing.

## Requirements

- Linux with an appropriate GNOME Shell session.
- The GNOME GJS runtime (normally installed with GNOME Shell) and a locally installed [Dwork CLI 0.7.0+](../../README.md#install).
- For lifecycle actions, a host terminal accessible to GNOME Shell: the
  XDG terminal launcher (`xdg-terminal-exec`), Ptyxis, GNOME Terminal or
  GNOME Console. Terminal profiles must execute locally, not in a container.
- The Docker/Compose and host-service dependencies required by your own
  workspace configuration; host-only projects need no Docker.

The extension neither installs Dwork nor launches anything during installation
or enabling. It never requests root privileges.

## Build, install and uninstall

In a checkout of the Dwork repository:

```sh
cd integrations/gnome
python3 -B build.py
gnome-extensions install --force 'dist/dwork@hayyaun.github.io.shell-extension.zip'
```

The builder uses Python 3 and `glib-compile-schemas` (often provided by
`libglib2.0-bin` on Debian/Ubuntu or GLib on Fedora). Log out and log in if the
Shell has not discovered the installed extension, then enable it:

```sh
gnome-extensions enable dwork@hayyaun.github.io
```

Open the Dwork icon in the GNOME top panel. Set **Dwork executable** in **Dwork
preferences** if the GUI cannot discover the CLI. This accepts a local absolute
executable path, not a shell command. Empty searches `~/.local/bin/dwork`,
`/usr/local/bin/dwork` and absolute PATH entries. Shell functions and aliases
alone are not executable paths.

Remove only this extension with:

```sh
gnome-extensions disable dwork@hayyaun.github.io
gnome-extensions uninstall dwork@hayyaun.github.io
```

This does not change the Dwork registry or running services.

## Workflow

Opening the menu reads the [schema-version 1 JSON inventory](../../docs/json/README.md)
asynchronously. Search by name/path or paginate. Expand a workspace for its
observed status, container counts if known, active host-service counts if
reported, tracked task counts and protection flag. Unknown data is labelled
rather than treated as stopped or zero; active does not mean HTTP-ready.

- **Open workspace folder:** re-read registration identity, then open the
  existing local directory in the default file manager.
- **Start…:** opens a terminal with the named `dwork up NAME --confirm-plan`
  workflow; other registered workspaces stay running.
- **Switch…:** opens the named `dwork switch NAME --confirm-plan` workflow;
  Dwork's outgoing-workspace shutdown and lock policies apply.
- **Stop…:** opens `dwork down NAME`, scoped only to the chosen registration.

Each mutation is handed to a real interactive terminal. Before calling Dwork
there, the extension helper verifies the same saved name and absolute path
still exist in the current inventory. Both activation commands force fresh
plan review even if the project sets `confirm: false`. Dwork owns the complete
plan, runtime ownership check, operation lock and all prompts. Stop uses the
CLI's own shutdown confirmation (no prompt is needed if nothing must stop).
Select the action, review the actual CLI plan in the terminal, then answer each
question. No automatic answers, frontend directories, approvals or direct
Docker mutations are used. No shell evaluates interpolated command strings.

Closing a terminal before confirmation is not approval; previously approved
steps may already have run, so check Dwork status before retrying. The GNOME
extension does not interpret launch success as workspace activation. Open the
menu again to see fresh observed status. It performs no idle polling or
background resource sampling and stops its outstanding read helpers when
disabled.

## Tests and packaging

From this directory, with GJS, Python 3.10+, Dwork's normal PyYAML dependency
and Node.js 22+ for contract and syntax tests:

```sh
node --test tests/contract.test.mjs
python3 -B -m unittest discover -s tests -v
node --check contract.js
node --check dwork_client.js
node --check extension.js
node --check prefs.js
glib-compile-schemas --strict --dry-run schemas
python3 -B build.py
```

The pure JavaScript contract tests check strict inventory parsing and literal
terminal argv. The Python test harness (not shipped in the extension) starts
the standalone GJS adapter and executes the real checkout's Dwork CLI in
temporary home/state directories. These tests require GJS; they are skipped
if it is missing.
It registers two host-only temporary projects, tests read-only listing/folder
resolution, denies named activation through a real pseudo-terminal (including
configuration opting out of confirmation), and verifies the registry remains
byte-for-byte unchanged. It never activates or stops actual workloads.

Before publishing, test the ZIP on a GNOME session for each version actually
declared supported; narrow the shell-version array if needed. Check panel
rendering/search, preferences, native terminal handoff for supported launchers,
decline/close behavior, and enable/disable cleanup. Capture a screenshot of the
real panel and submit the tested source ZIP through
[GNOME Extensions](https://extensions.gnome.org/upload/), following the
[Shell extension review guidelines](https://gjs.guide/extensions/review-guidelines/review-guidelines.html)
and [best practices](https://gjs.guide/extensions/review-guidelines/best-practices.html).
Review and acceptance are not guaranteed.

The GNOME extension code is GPL-2.0-or-later (see [LICENSE](LICENSE)); the
existing Dwork CLI remains MIT-licensed. The symbolic panel icon adapts the
Dwork logo from the VS Code integration, MIT-licensed (see [LICENSE.logo](LICENSE.logo)).
