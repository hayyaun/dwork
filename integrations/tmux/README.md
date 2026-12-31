# Dwork Workspaces for tmux

A lightweight workspace picker launched in its own tmux window. Start, Switch,
Stop and Open are available without leaving the terminal. The Dwork CLI remains
the authority for plans, ownership and lifecycle policy; the plugin never
invokes Docker directly or changes other tmux sessions.

## Requirements

- tmux 3.2+ and Python 3.10+ on Linux, macOS or inside WSL2.
- Installed Dwork CLI 0.7.0+, with saved workspace registrations.
- Docker/Compose only as required by the selected workspace.

## Install from source

```sh
git clone https://github.com/hayyaun/dwork.git ~/.local/share/dwork-source
```

Add to your `~/.tmux.conf`:

```tmux
# Optional, default is M-d (Alt+d after the prefix)
set -g @dwork-key M-d
run-shell '~/.local/share/dwork-source/integrations/tmux/dwork.tmux'
```

Reload tmux configuration (`prefix :source-file ~/.tmux.conf`).
The script keeps existing bindings instead of overwriting them. If the key is
taken, choose an unused key and reload. To change the key after a successful
install, explicitly unbind the old key first.

The `integrations/tmux` directory is ready for [TPM](https://github.com/tmux-plugins/tpm)
distribution: its executable `dwork.tmux` is a root plugin entry point. TPM
loads root `*.tmux` files, not a monorepo's internal subdirectory. For installation
using `set -g @plugin 'OWNER/REPOSITORY'`, maintain a standalone repository with
the contents of this directory at its root. Until published separately, use the
monorepo source installation above.

The CLI is searched on absolute PATH entries and `~/.local/bin`, or via an
absolute `DWORK_EXECUTABLE` environment override in the tmux server environment.
The server must have access to the same installed CLI and registration state.
If an existing server was started with an older PATH, update its environment
before launching the picker. No project-specific executable settings are read.

## Use

Press the tmux prefix and Alt+d (or your configured key). A new interactive
window shows the registered workspace inventory with observed container, task,
and optional host-service counts and protection hints. Choose a workspace by
number, then:

1. **Open shell in folder**: replace the picker with your interactive shell in
   that folder. No services start, stop or switch.
2. **Start**: start only that workspace.
3. **Switch**: apply Dwork's own outgoing-workspace shutdown policy.
4. **Stop**: stop only eligible workloads of that registry entry.

Enter cancels an action. `r` refreshes the inventory; `q` closes the picker.
The picker uses the JSON schema-v1 contract and does not guess counts or treat
unknown observations as ready. It rechecks the equal name/path registration
immediately before acting. All operations run with literal argv within the
current TTY, never as shell strings built from workspace names or paths.

Start and Switch always pass `--confirm-plan`; Stop retains the normal CLI
shutdown consent. The fresh plan and subsequent CLI prompts are answered in
the picker window. The inherited graphical confirmation override is removed.
There are no remembered approvals. Exit code zero may mean cancellation; the
picker therefore returns to the list rather than automatically opening a
workspace. Closing the window interrupts the interactive command; already
approved work can continue. Inspect output/status before retrying.

## Verification

From the Dwork repository root, with Python requirements installed:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s integrations/tmux/tests -v
```

This tests schema handling, argument allowlisting, changing registrations, safe
binding setup, and a real PTY conversation with the checkout CLI in a temporary
host-only registry. The native tmux socket smoke is separate; it uses a
private temporary tmux server, and never touches a regular server. No Docker
workload is needed.

```sh
python3 -B integrations/tmux/tests/native_smoke.py
```
