<div align="center">

<img src="docs/assets/readme-hero.png" alt="dwork — switch your development workspace with one command" width="100%">

<p><strong>Your project. Its containers. Your terminals. One command.</strong></p>

<p>
  <a href="docs/installation/README.md"><img alt="Linux, macOS, and WSL2" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20WSL2-3fb950?style=flat-square"></a>
  <a href="#install"><img alt="Install with curl" src="https://img.shields.io/badge/install-curl-3fb950?style=flat-square"></a>
  <a href="https://github.com/hayyaun/dwork/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/hayyaun/dwork?style=flat-square"></a>
</p>

<a href="#get-started">Get started</a> ·
<a href="examples/README.md">Examples</a> ·
<a href="docs/README.md">Documentation</a>

</div>

`dwork` switches your development workspace. It resumes a project's existing
containers, waits for healthy dependencies, and opens your commands and browser URLs.
Switches stop eligible registered workspaces; locked workspaces and unregistered
projects stay running. Use `dwork scan` to find and remember existing projects;
see [getting started](#get-started).

The 0.7.0 CLI adds an optional frontend protocol, read-only scan results, container
resource metrics, Kitty support, and explicit Linux user systemd Host Services. [Shipyard for Noctalia](https://github.com/hayyaun/shipyard)
is an example of a separate graphical frontend. An independent [Dwork plugin for Noctalia](integrations/noctalia/dwork/README.md) with an opt-in versioned IPC adapter is in development; it rejects malformed requests without launching Dwork. No GUI is required to use dwork.

## Optional integrations

Install [Dwork CLI 0.7.0 or newer](#install) first, then choose the clients you need.
These integrations are installed separately; none is required by the CLI.

- **Editor:** Dwork Workspaces — [VS Code Marketplace](https://marketplace.visualstudio.com/items?itemName=hayyaun.dwork) · [Open VSX](https://open-vsx.org/extension/hayyaun/dwork) · [Setup and usage](integrations/vscode/README.md).
- **AI tools:** Dwork MCP (read-only discovery and planning) — [PyPI](https://pypi.org/project/dwork-mcp/) · [MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.hayyaun%2Fdwork) · [Client setup](integrations/mcp/README.md).
- **Desktop:** [Noctalia](integrations/noctalia/dwork/README.md) (community submission pending) and [Raycast](integrations/raycast/README.md) (macOS source preview, not yet in the Store).

[All integrations and platform requirements](integrations/README.md).

## Install

```sh
sh -c "$(curl -fsSL https://raw.githubusercontent.com/hayyaun/dwork/main/install.sh)"
```

Installs the latest `main` source for your user with isolated Python dependencies.
No `sudo` or shell sourcing required. If `~/.local/bin` is missing from `PATH`,
the installer prints the line to add it.

Requires Git, Make, curl, and Python with `venv`: **3.10+ on Linux/WSL2** or
**3.13+ on macOS**. Container workspaces also need Docker and Docker Compose;
terminal tasks need a [supported terminal](docs/terminals/README.md).

[Inspect the installer](install.sh) ·
[Installation, updates, and removal](docs/installation/README.md) ·
[v0.7.0 release packages](https://github.com/hayyaun/dwork/releases/tag/v0.7.0) ·
[Releases and package checks](docs/publishing/README.md)

### Optional tray companion

Switch saved workspaces from your desktop tray. On **native Linux or macOS**,
include the separate tray package during installation:

```sh
TRAY=1 sh -c "$(curl -fsSL https://raw.githubusercontent.com/hayyaun/dwork/main/install.sh)"
```

[Prerequisites and manual launch](docs/installation/README.md#optional-native-tray).
Installation does not launch the tray or enable login startup. Native Linux/macOS
users can optionally run `dwork-tray --autostart enable` for their next graphical
login. [Startup options](docs/companion/README.md#startup-at-login-is-opt-in).

On **Windows/WSL2**, use the [portable ZIP](https://github.com/hayyaun/dwork/releases/download/v0.7.0/dwork-tray-0.2.3-windows-x64.zip);
no separate Windows Python is needed.
[Windows setup](docs/companion/README.md#set-up-the-portable-app) ·
[Optional sign-in startup](docs/companion/README.md#windowswsl-start-at-sign-in-with-a-shortcut).

## Get started

Watch the 42-second demo:

https://github.com/user-attachments/assets/2bec83a2-a3e3-4c21-bb5f-c950d206d61e

Find your projects, then switch to one:

```sh
cd ~/projects
dwork scan           # Find and remember workspaces
dwork list           # Show their names
dwork switch my-app  # Use a name from the list
```

`scan` finds `dwork.yml` workspaces and lets you select existing Compose projects,
including those with `compose.yml`. See [Describe your workspace](#describe-your-workspace).
It saves projects without starting or stopping anything. Switching shows
the plan and asks for confirmation.

For a new config, use [agent setup](#let-your-coding-agent-set-it-up) or run `dwork init` inside your
project. This creates a starter `dwork.yml`. Since CLI 0.6.1, it also adds
guidance to `AGENTS.md` so coding agents know to start the environment with dwork
and keep the config up to date. Existing Compose projects work without a `dwork.yml`.

> dwork starts existing containers. It never creates, rebuilds, or removes them.
> Complete your project's initial setup and migrations first.

[All commands](docs/usage/README.md) ·
[Scanning, groups, and locks](docs/workspaces/README.md)

For graphical frontends, current source exposes read-only JSON discovery and
resource sampling, explicit selected registration and live-plan confirmations.
Native Linux terminal support also includes Kitty, with isolated tab sessions.
See [frontend integration](docs/usage/README.md#local-graphical-frontend-integration)
and [terminal launchers](docs/terminals/README.md#kitty-native-linux). Check
`dwork --help` for support in your installed build.


## Describe your workspace

CLI 0.6.1+ accepts an optional top-level `name: my-app` in `dwork.yml` as the
default for new registrations and `scan`. Omit it to keep the existing
Compose-project/directory default. Explicit `dwork register NAME` and saved names
take precedence; this does not rename the Compose project.
See [workspace naming](docs/configuration/README.md#name).

For a backend with a database, put this `dwork.yml` beside your Compose file:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/hayyaun/dwork/main/schemas/dwork.schema.json
version: 1
compose:
  enabled: true
  services: [postgres]

terminals:
  - title: Backend
    command: [make, run]
    wait_for:
      healthy: [postgres]
      timeout: 180

browsers:
  - url: http://localhost:3000
    wait_for:
      timeout: 60
```

**Start the database → wait for healthy → open the backend → open its URL when ready.**
Missing containers or failed health checks block dependent tasks.

[Copy a full-stack, Compose-only, or host-only example](examples/README.md) ·
[Configuration reference](docs/configuration/README.md)

For long-running Linux services, use [`host_services`](docs/configuration/README.md#host_services)
to manage exact project-owned user systemd units instead of relaunching terminal
commands. Reuse an active unit, wait for Docker or host-service readiness, and stop
registered units in reverse dependency order. A declared command can recreate a
missing transient unit. No system units or unrelated services are managed.

## Let your coding agent set it up

Install the optional agent skill with Node.js 22.20+:

```sh
npx skills add hayyaun/dwork --skill dwork -g
```

Then ask your agent: **"Use the dwork skill to create dwork.yml for this project."**
The skill inspects your existing commands and Compose services.
[Agent setup and usage](docs/skills/README.md)

## Explore more

- [Bash and Zsh completion, including macOS Bash 3.2](docs/completion/README.md)
- [Terminal options and background tasks](docs/terminals/README.md)
- [Browser selection and readiness checks](docs/browsers/README.md)
- [Optional tray companion](docs/companion/README.md), including a portable Windows app for WSL and a [replaceable icon](docs/companion/README.md#tray-icon)
- [Development, tests, and package build prerequisites](docs/development/README.md)
- [Landing website source](site/) with a transparent favicon · [Preview, publishing, and SEO guide](docs/website/README.md); run `make serve` to preview at http://localhost:8000
- [Social preview artwork](docs/assets/github-social-card-v2.png) · [Project media](docs/promotion/README.md)
- [All documentation](docs/README.md)
