---
name: dwork
description: Configure, review and troubleshoot dwork.yml development workspaces; inspect registered workspaces, preview requested start/switch/stop operations or manage explicitly requested groups. Use for Docker Compose, host services, terminal tasks, browser readiness and Dwork integrations.
---

# Dwork workspace workflow

Dwork manages **existing** development workloads. It starts existing Compose
containers, runs approved project-owned host services/tasks, and opens requested
browser URLs. A switch stops other eligible registered workloads first; named
`up NAME` is additive. Unregistered and protected projects stay running. Dwork
does not create, build, recreate or remove containers.

Work in the user's project, not the Dwork source repository.

## Choose the task

| User intent | First action |
| --- | --- |
| Create or edit configuration | Inspect project files, then follow the configuration workflow below |
| Check configuration | `dwork validate` in the workspace directory |
| Diagnose environment or launcher | `dwork doctor`; inspect errors, then read the runtime reference |
| List saved workspaces | `dwork list --json` (read-only); use `--names` for names only |
| Discover candidates | `dwork scan PATH... --json` on supported versions; no registration |
| Start only a named workspace | `dwork up NAME --dry-run` |
| Switch to a named workspace | `dwork switch NAME --dry-run` |
| Stop a named workspace | `dwork down NAME --dry-run` |
| Manage groups, registry or locks | Inspect saved state and consult the relevant reference before editing |

Check `dwork --version` and installed help. If the CLI is missing or a command
is unsupported, perform static checks and explain the limitation. Do not
install, upgrade, or bypass validation automatically.

## References (load only what the task needs)

- [Configuration](references/configuration.md): exact YAML fields, schema
  modeline, Compose selection, task/browser/host readiness, examples, registry
  and groups. **Read the relevant sections before writing YAML.**
- [Runtime and integrations](references/runtime.md): release compatibility,
  installation, diagnostics, shutdown policy, JSON/IPC, agent and GUI clients.
  Read for operations, recovery, installation or frontend integration work.

## Configuration workflow

1. Locate the nearest `dwork.yml` in the target directory or its parents.
   Configs are not merged. Preserve intentionally shared settings and comments.
   In a monorepo, establish which directory is the intended workspace.
2. Read project instructions, README, Compose model and overrides, package
   scripts, Make targets, and existing startup scripts. Use actual Compose
   **service names**, not container names. Identify commands already running
   in containers versus commands that belong on the host.
3. Derive working directories, commands, ports and readiness endpoints from
   the project. Ask only when the evidence cannot determine the intended
   development workflow. Never invent commands, paths, services or health checks.
4. Write the minimal version-1 config. `dwork init --dry-run` can preview
   the starter and AGENTS.md guidance; `dwork init` writes only when requested,
   refuses an existing config, and does not infer project commands.
5. Validate with the workflow below; report what changed and what remains
   unverified. Leave actual activation to the user unless explicitly requested.

### Configuration constraints

- Use `version: 1` and supported fields only. Preserve/add the schema modeline
  from the reference; the schema on main may be newer than the installed CLI.
- Use `compose.enabled: false` for host-only projects; omit Compose files,
  services and container health prerequisites. Otherwise use the project's
  Compose files and service names. Keep the existing file order. A service
  selection does not protect other registered workspaces during a switch.
- Use literal argv lists and YAML-relative task `cwd`; prefer existing scripts
  for compound commands. Keep terminal launcher/window defaults unless asked.
  Detached commands use `window: none` only when requested.
- Include `wait_for.healthy` only for Compose services with configured health
  checks. Use `host_services` only for explicit project-owned Linux user
  systemd units (0.7.0+). Verify exact unit, local cwd, dependencies, and safe
  loopback HTTP readiness. Do not install/enable units or expose secrets.
- Add `browsers` only when requested. Default new browser entries to
  `wait_for: false`; use an explicit HTTP readiness mapping only when requested.
  Browser selection/waiting/confirmation are independent; WSL uses Windows
  browsers. Preserve previously requested readiness when editing unrelated fields.
- `name` is a default registration name, not a way to rename saved workspaces.
  `locked: true` protects a workspace; temporary `lock`/`unlock` change
  personal registry state, not YAML. See the reference for protection rules.
- `display.icon` is optional presentation metadata on development source
  (not published 0.7.0). Use an existing supported project-relative image;
  check the actual CLI before adding this key.
- Keep YAML root, task and browser confirmations enabled by default. Any
  `confirm: false` must be explicitly requested and supported by the runtime.
  Prompt opt-outs do not authorize a different action or other consent stages.
- Never copy credentials or ephemeral machine paths into shared config.
  For a personal `dwork.yml`, consider an exact ignore rule or local
  `.git/info/exclude` with approval. Preserve intentionally tracked configs;
  an ignore rule does not untrack an existing file.

## Validate and troubleshoot

Run from the directory containing the workspace config:

```sh
dwork validate
dwork --dry-run
```

`validate` checks config, paths and Compose references without registration
or workloads; Compose validation requires the Compose CLI, not the daemon.
`--dry-run` previews activation/shutdown without starting, stopping, waiting,
opening apps or consenting. Compose previews inspect Docker and need access.
Only an entirely host-only registry needs no Docker for a switch.

Inspect warnings, not only exit status; missing containers or blocked launchers
may prevent startup. Use `dwork doctor` for dependency checks. Neither a
successful preview nor doctor proves HTTP readiness or a graphical UI.
If validation is unavailable, report static checks and the actual blocker;
do not claim a runtime test passed. Record the actual runtime version and
distinguish stable packages from exact development checkouts.

## Consent and lifecycle (non-negotiable)

- Generating YAML, inventory, a cached approval or a dry-run never authorizes
  installing dependencies, registering, changing locks/groups, launching,
  stopping, switching, or modifying workloads.
- Ordinary `scan` writes registrations. Read-only `scan --json` discovers;
  `scan --add PATH` registers only the selected candidate with authorization.
  Explicit host-service registration is required.
- Named `up` starts only requested workspaces; `switch` may stop others.
  Bare `down` can stop all eligible registrations; prefer named scope.
  Groups are flat personal metadata, not YAML or locks. Inspect their members.
- When a live activation is requested, inspect a fresh plan and use the real
  interactive CLI. Supported explicit named `up`/`switch` accept
  `--confirm-plan`. Present each actual prompt to the human; do not feed
  answers automatically, write private frontend replies, or override protection.
- Registration/activation, group, task and browser consents are separate.
  Stop on unconfirmed/failed operations; report what changed, what was skipped,
  and what remains. Do not invent a recovery command from display text.
- Use version-1 JSON for integrations. Unknown values are not zero; status
  does not prove readiness or ownership. MCP tools provide read-only inventory
  and previews, not permission to mutate. Never bypass controller or lock checks.

Report the selected commands/services, prerequisites and validation result.
If the user asks to open a page only, do not infer authorization to switch,
start unrelated tasks, register, or stop existing workloads.
