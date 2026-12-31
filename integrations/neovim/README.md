# Dwork Workspaces for Neovim

A small native Lua integration. Select a registered workspace with
`vim.ui.select`, view its observed status and open the folder or run an
interactive Dwork lifecycle command without leaving Neovim. Any existing
Telescope, fzf-lua or other `vim.ui.select` provider can supply the picker UI;
none is required.

## Requirements

- Neovim 0.10+ on Linux, macOS, or inside WSL2.
- An installed local Dwork CLI 0.7.0+ and your own saved registrations.
- Docker/Compose only if required by the selected workspace.

## Install from the monorepo

Clone the Dwork source separately from the installed CLI:

```sh
git clone https://github.com/hayyaun/dwork.git ~/.local/share/dwork-source
```

In your `init.lua`, append the plugin's runtime directory before Neovim loads
plugins:

```lua
vim.opt.runtimepath:append(vim.fn.expand("~/.local/share/dwork-source/integrations/neovim"))
-- Optional: dwork is discovered on absolute PATH entries and ~/.local/bin.
-- require("dwork").setup({ executable = "/absolute/path/to/dwork" })
```

Restart Neovim. This is a source installation, not a claim of publication in a
Neovim plugin directory. The directory contains the complete plugin layout
(`lua/`, `plugin/`) and can also be distributed as a standalone repository
for standard plugin-manager installation.

## Use

- `:Dwork`: choose any registered workspace, then choose an action.
- `:DworkOpen`: open a new empty tab with its own tab-local working directory.
  Existing buffers and the global working directory are preserved.
- `:DworkStart`: start only the selected workspace.
- `:DworkSwitch`: apply Dwork's usual outgoing-workspace shutdown policy.
- `:DworkStop`: stop eligible workloads belonging to the selected registration.

The inventory is asynchronous with a bounded timeout (15 seconds by default,
configurable with `setup({ timeout_ms = 15000 })`). It reads fresh schema-v1
`dwork list --json` output for each picker, shows unknown data as unknown,
and rechecks the selected name/path before acting. No polling or persistent
background service runs. Cancelling the workspace or action chooser does
nothing.

Start and Switch always pass `--confirm-plan`; Stop uses Dwork's normal shutdown
consent. A real terminal split shows the current CLI output, including all
fresh confirmation requests. Type your answers directly into it. No frontend
approval channels or cached decisions are used. Running only one operation
terminal at a time prevents accidental double submissions. Use the Open action
separately: a CLI exit status of zero can mean the user declined the plan.
Closing a terminal interrupts its command; already-approved work may continue
under Dwork's policy. Review the output/status before retrying.

The configured executable is a user-owned absolute path, never a per-project
setting. All CLI requests use argument arrays, and the frontend environment
override is removed before starting the CLI. No shell command is constructed
from registry data. Dwork owns all lifecycle safety, ownership, and lock policy.

## Verification

From the Dwork repository root (Python requirements installed):

```sh
NVIM=nvim python3 integrations/neovim/tests/smoke.py
```

This runs real headless Neovim and the checkout CLI against an isolated
temporary host-only registry. It tests the picker cancellation and folder
opening, schema/argv handling, forced interactive activation confirmation even
with `confirm: false`, explicit decline, and unchanged registered observation.
No Docker workload is needed. Third-party picker UI themes and macOS are not
covered by the headless test.
