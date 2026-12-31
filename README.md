<div align="center">

<img src="docs/assets/readme-hero.png" alt="Dwork — switch your development workspace with one command" width="100%">

<p><strong>Your project. Its containers. Your terminals. One command.</strong></p>

<p>
  <a href="https://github.com/hayyaun/dwork/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/hayyaun/dwork?style=flat-square&color=3fb950"></a>
  <a href="docs/installation/README.md"><img alt="Linux, macOS, and WSL2" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20WSL2-3fb950?style=flat-square"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-3fb950?style=flat-square"></a>
  <a href="https://github.com/hayyaun/dwork/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/hayyaun/dwork?style=flat-square"></a>
</p>

<p>
  <a href="#get-started"><strong>Get started</strong></a> ·
  <a href="#see-it-in-action">Watch the film</a> ·
  <a href="#optional-integrations">Integrations</a> ·
  <a href="examples/README.md">Examples</a> ·
  <a href="docs/README.md">Docs</a>
</p>

</div>

**Dwork is a local development workspace manager.** Switch between projects
without remembering which containers, terminals, host services, or browser tabs
you need to start each time. Describe your environment once, then let Dwork
bring it back in the right order.

## See it in action

A 39-second product tour: discover workspaces, review a switch plan, start
dependencies in order, and keep unrelated projects running.

https://github.com/user-attachments/assets/f845c766-738b-407b-8a7d-6c7f465ca65f

[Try it yourself ↓](#get-started)

## Why Dwork?

Docker Compose manages containers. A development workspace is often more than
that: an API running on the host, a frontend watcher, a database, and a browser
page that is only useful once the server is ready. Dwork coordinates those pieces
without replacing Compose or your editor.

| Capability | What it means for your workflow |
| --- | --- |
| **Discover** | Discover `dwork.yml` workspaces, select existing Compose-only projects, and inspect saved workspace status. |
| **Switch** | Preview and confirm the transition from one saved workspace to another, from any directory. |
| **Orchestrate** | Resume existing containers, wait for health checks, launch tracked commands and host services, then open ready URLs. |
| **Protect** | Keep locked and unregistered projects running; manage only eligible registered workloads. |

> [!IMPORTANT]
> Dwork resumes existing containers. It never creates, rebuilds, or removes them.
> Complete the project's initial setup and migrations first. Host-only workspaces
> do not require Docker.

## Get started

### Install

```sh
sh -c "$(curl -fsSL https://raw.githubusercontent.com/hayyaun/dwork/main/install.sh)"
```

Installs the latest `main` source for your user with isolated Python dependencies.
No `sudo` or shell sourcing is required. If `~/.local/bin` is missing from
`PATH`, the installer prints the line to add it.

**Prerequisites:** Git, Make, curl, and Python with `venv` (3.10+ on Linux/WSL2,
3.13+ on macOS). Container workspaces also need Docker and Docker Compose;
terminal tasks need a [supported terminal](docs/terminals/README.md).

The shell installer also prints the optional [agent skill install command](#let-your-coding-agent-set-it-up) after success; it does not install the skill or Node.js.

[Inspect the installer](install.sh) · [Installation guide](docs/installation/README.md)
· [v0.7.0 release packages](https://github.com/hayyaun/dwork/releases/tag/v0.7.0)

### Discover and switch

```sh
cd ~/projects
dwork scan           # Discover workspaces and select Compose projects
dwork list           # See saved workspaces
dwork switch my-app  # Pick a name from the list
```

Scanning registers discovered `dwork.yml` workspaces and lets you select
Compose-only projects; it never starts or stops workloads. When you switch, Dwork
shows the plan and asks for confirmation. Want to inspect it without making
changes?

```sh
dwork switch my-app --dry-run
```

Existing Compose projects work without a `dwork.yml`. For a new configuration,
run `dwork init` inside the project to create a starter file and add workspace
guidance to `AGENTS.md` for coding agents.

[All commands](docs/usage/README.md) · [Workspaces, groups, and locks](docs/workspaces/README.md)

## Describe your workspace

Put a small `dwork.yml` beside your Compose file to define what starts and when.
For example, a backend that waits for PostgreSQL and opens its URL when ready:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/hayyaun/dwork/main/schemas/dwork.schema.json
version: 1
name: my-app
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

**PostgreSQL starts → health check passes → backend opens → browser opens when ready.**

Missing containers or failed health checks block dependent tasks. The optional
`name` sets the default saved workspace name; it does not rename the Compose
project. Explicit registrations take precedence.

Choose an example to start from:

- [Full-stack workspace](examples/full-stack.yml) — containers, backend, frontend and browser.
- [Compose-only workspace](examples/compose-only.yml) — reuse existing services.
- [Host-only workspace](examples/host-only.yml) — commands without Docker.

For long-running Linux services, Dwork 0.7.0 also supports
[project-owned user systemd host services](docs/configuration/README.md#host_services):
reuse active units, wait for dependencies, and stop them in reverse dependency
order. It does not manage system units or unrelated services.

[Configuration reference](docs/configuration/README.md) · [Workspace naming](docs/configuration/README.md#name)
· [Kitty and other terminals](docs/terminals/README.md)

## Let your coding agent set it up

Prefer describing your workflow to an agent instead of writing YAML by hand?
Install the optional skill with Node.js 22.20+:

```sh
npx skills add hayyaun/dwork --skill dwork -g
```

Then ask: **"Use the dwork skill to create dwork.yml for this project."**

The skill inspects your existing commands and Compose services. Review the
generated configuration and activation plan before starting anything.
[Agent setup and usage](docs/skills/README.md) · [Browse on skills.sh](https://www.skills.sh/hayyaun/dwork/dwork).

## Optional integrations

Use the CLI by itself, or choose the interface that fits how you work.
All clients are optional and installed independently of Dwork CLI 0.7.0+.

| Client | What you get | Availability |
| --- | --- | --- |
| **[VS Code](integrations/vscode/README.md)** | Workspace sidebar, picker and lifecycle commands | [Marketplace](https://marketplace.visualstudio.com/items?itemName=hayyaun.dwork) · [Open VSX](https://open-vsx.org/extension/hayyaun/dwork) |
| **[MCP](integrations/mcp/README.md)** | Read-only discovery and plans for coding agents | [PyPI](https://pypi.org/project/dwork-mcp/) · [Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.hayyaun%2Fdwork) |
| **[Desktop tray](docs/companion/README.md)** | Switch saved workspaces from your system tray | [Install](#optional-tray-companion) |
| **[Noctalia](integrations/noctalia/dwork/README.md)** | Desktop workspace panel and opt-in IPC | [Community submission pending](https://github.com/noctalia-dev/community-plugins/discussions/2017) |
| **[Raycast](integrations/raycast/README.md)** | Workspace actions from the macOS launcher | Source preview; not in the Store yet |
| **[JetBrains](integrations/jetbrains/README.md)** | IDE workspace tool window | Source preview; IDEA 2026.2/2026.3 builds and Plugin Verifier passed; native smoke test and Marketplace submission pending |
| **[Neovim](integrations/neovim/README.md)** | Native workspace picker and CLI terminal | Source preview |
| **[KDE / KRunner](integrations/kde/README.md)** | Search registered workspaces from Plasma | Source preview |
| **[GNOME Shell](integrations/gnome/README.md)** | Workspace panel menu | Source preview |
| **[tmux](integrations/tmux/README.md)** | Workspace picker from a terminal session | Source preview |
| **[GitHub Actions](integrations/github-action/README.md)** | Validate configuration in CI without starting services | [Standalone source](https://github.com/hayyaun/dwork-validate-action); Marketplace pending |
| **[Agent plugins](integrations/agents/README.md)** | Claude Code and Codex plugin packaging, skill and local MCP | Source install; directory publication subject to approval |
| **[Agent skill](docs/skills/README.md)** | Project configuration guidance across coding agents | [skills.sh](https://www.skills.sh/hayyaun/dwork/dwork) |

Dwork remains the lifecycle engine: the CLI owns confirmations, locks and
scope checks. The independent [Shipyard prototype](https://github.com/hayyaun/shipyard)
demonstrates an optional graphical integration. See the [integration contracts](integrations/README.md)
and [frontend protocol](docs/usage/README.md#local-graphical-frontend-integration)
for read-only JSON discovery, resource sampling and live-plan confirmations.

### Optional tray companion

<details>
<summary><strong>Install the native or Windows/WSL2 tray app</strong></summary>

On native Linux and macOS, install the separate tray package with the CLI:

```sh
TRAY=1 sh -c "$(curl -fsSL https://raw.githubusercontent.com/hayyaun/dwork/main/install.sh)"
```

On Windows/WSL2, use the [portable ZIP](https://github.com/hayyaun/dwork/releases/download/v0.7.0/dwork-tray-0.2.3-windows-x64.zip);
no separate Windows Python is needed.

Installation does not launch the tray or enable startup at login. Native Linux
and macOS users can opt in with `dwork-tray --autostart enable`.

[Native prerequisites and manual launch](docs/installation/README.md#optional-native-tray)
· [Windows setup](docs/companion/README.md#set-up-the-portable-app)
· [Startup options](docs/companion/README.md#startup-at-login-is-opt-in)
· [Windows sign-in startup](docs/companion/README.md#windowswsl-start-at-sign-in-with-a-shortcut)

</details>

## Explore more

| Topic | Guide |
| --- | --- |
| Daily workflows | [Usage](docs/usage/README.md) · [Groups and locks](docs/workspaces/README.md) · [Bash and Zsh completion](docs/completion/README.md) |
| Customize | [Configuration](docs/configuration/README.md) · [Terminal launchers](docs/terminals/README.md) · [Browser readiness](docs/browsers/README.md) |
| Integrate | [JSON status](docs/json/README.md) · [Integration contracts](integrations/README.md) |
| Contribute | [Development and tests](docs/development/README.md) · [Packaging](packaging/README.md) · [Publishing](docs/publishing/README.md) |
| Project media | [Promotion guide](docs/promotion/README.md) · [Social preview](docs/assets/github-social-card-v2.png) · [Website guide](docs/website/README.md) |

[**Browse all documentation →**](docs/README.md)

---

<div align="center">

Open source, licensed under <a href="LICENSE">MIT</a>.<br>
If Dwork helps you stay in flow, <a href="https://github.com/hayyaun/dwork">star the project</a>.

</div>
