# Dwork Workspaces for Visual Studio Code

An optional VS Code integration for the [Dwork CLI](https://github.com/hayyaun/dwork#install), for
switching between registered development environments without leaving the
editor. Start the selected project’s Compose and host services and stop eligible
outgoing environments through the Dwork CLI, then open the project in VS Code. It isn't a Docker manager or a replacement for Dwork's registry,
ownership checks, tasks, host services, or lifecycle rules.

## Requirements

- VS Code 1.85+ and Dwork 0.7.0+ installed on the same host as the extension.
- Linux, macOS, or WSL2 through a VS Code WSL window. Native Windows, virtual
  workspaces and other remote hosts are not supported.
- A trusted workspace. The extension cannot run host actions in Restricted Mode.
- Existing Dwork registrations; use the [CLI](https://github.com/hayyaun/dwork/blob/main/docs/usage/README.md)
  to register or configure workspaces.

The extension searches absolute entries on the host's PATH and
`~/.local/bin/dwork`. If needed, set an absolute executable path in **User
Settings** (`dwork.executable`); per-project settings cannot choose the host
executable.

## Install

Install **Dwork Workspaces** (`hayyaun.dwork`) from the
[VS Code Marketplace](https://marketplace.visualstudio.com/items?itemName=hayyaun.dwork)
or [Open VSX](https://open-vsx.org/extension/hayyaun/dwork), or search for
`hayyaun.dwork` in your editor's Extensions view. The Dwork CLI must already
be installed on the extension host (inside WSL when using a WSL window).

## Usage

The Activity Bar and extension listing use the project’s existing Dwork logo.
Open the **Dwork** icon in the Activity Bar or click **Dwork** in the status
bar. The sidebar lists registered workspaces, observed container counts,
tracked tasks, active host-service units, and protection hints. Refresh with
the sidebar's refresh button, or **Dwork: Refresh Workspaces**. The list
refreshes when the view regains visibility or window focus, and after an
operation, but does not continuously poll Docker.

The Command Palette and sidebar provide:

| Command | Behavior |
| --- | --- |
| Switch Workspace | Switch to a selected registered workspace. After successful, non-declined completion, open its folder in a new VS Code window. |
| Start Workspace | Start only the selected workspace; leave other workspaces running. |
| Stop Workspace | Stop eligible workloads belonging to the selected workspace. |
| Preview Workspace Action | Display the CLI dry-run plan for Start, Stop, or Switch in the Dwork Output panel. |
| Open Workspace Folder | Open the registered folder without changing any workload. |
| Show Dwork Output | Show the CLI's operation output. |

Start, Switch and Stop launch an exact named CLI operation. Start and Switch
always use `--confirm-plan`; all CLI consent requests, including subsequent
task and browser prompts, are shown individually, with the fresh CLI plan
and Output panel. A dismissal is a denial; timed-out requests are never
approved. The CLI's own locks and policy are authoritative. It may decline a
plan with exit code zero; the extension does not open a switched folder on
a declined or expired prompt. Preflight times out after 60 seconds if the CLI has not requested consent;
once consent is requested, long operations continue under CLI control and the
Output panel shows their progress. Folder opening uses a new window to
avoid replacing unsaved editor buffers.

## Development and local testing

There are no runtime npm dependencies. Development tests use Node.js 22.
From this directory:

```sh
npm run check
npm test
code --extensionDevelopmentPath="$PWD"
```

The last command starts an Extension Development Host; use a test Dwork
registry for operation tests. A repeatable, read-only host smoke is also available
as `test/extension-host.js` via VS Code's `--extensionTestsPath`. Use a disposable
`XDG_STATE_HOME`, separate `--user-data-dir` and `--extensions-dir` for the
development host; the test does not run lifecycle actions.

To package locally, if the VS Code Extension
CLI (`@vscode/vsce`) is already installed:

```sh
vsce package
```

Install the resulting VSIX only if you want to use it in your regular profile.
Marketplace publishing is a separate step, not part of development.

The extension uses the documented [schema version 1 read-only JSON
interface](https://github.com/hayyaun/dwork/blob/main/docs/json/README.md) and [local frontend confirmation
protocol](https://github.com/hayyaun/dwork/blob/main/docs/usage/README.md#local-graphical-frontend-integration).
Each operation owns a private temporary directory with atomic replies
bound to the CLI's exact one-use request ID. It invokes only fixed arguments
via the host process API (never shell execution), and never uses a cached
approval. Unsupported JSON schemas fail closed. No Docker API, daemon,
persistent background process, or telemetry is added.
