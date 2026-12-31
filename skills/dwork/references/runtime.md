# Dwork runtime, operations and integrations

Use this reference when a task involves runtime versions, installation,
workspace operations, optional clients, or recovery. For exact YAML and
examples, read [configuration.md](configuration.md).

## Contents

- [Compatibility and installation](#compatibility-and-installation)
- [Workspace lifecycle and ownership](#workspace-lifecycle-and-ownership)
- [Diagnostics and recovery](#diagnostics-and-recovery)
- [Integrations and observation](#integrations-and-observation)

## Compatibility and installation

Check `dwork --version` (0.4.0+) and installed CLI help. Older versions may
require package metadata or the source tag. The skill is independent of the
installed CLI; updating it does not upgrade the executable.

| Runtime | Capabilities |
| --- | --- |
| 0.3.0+ | macOS/browser options |
| 0.4.0+ | tracked task shutdown, plan previews, validation/doctor, temporary locks, JSON list/status |
| 0.5.0+ | named additive up, named down, positional multi-root scan |
| 0.6.0+ | reusable named groups (personal registry v2) |
| 0.6.1+ | optional name; init adds AGENTS.md guidance |
| 0.7.0+ | explicit Linux systemd user services (registry v3), JSON discovery, frontend consent, container metrics, Kitty |
| Development source | optional presentation-only workspace display.icon; verify exact runtime |

Use [GitHub release 0.7.0](https://github.com/hayyaun/dwork/releases/tag/v0.7.0)
and [installation guide](https://github.com/hayyaun/dwork/blob/main/docs/installation/README.md)
to verify available packages and checksums. A source formula does not mean a
public Homebrew tap is available. Do not install by default. The curl installer
clones current main and invokes make install in a temporary directory; it requires
curl, Git, Make and Python with venv/pip (3.10+ on Linux/WSL2 and 3.13+ on macOS).
It supports PREFIX and PYTHON, leaves shell startup files alone, and deletes its
temporary checkout. After a successful regular install it prints the optional skill install command; it never runs npm or installs Node.js. Uninstall from a fresh/existing checkout with the same prefix.
Git is needed by source installation and package regression tests, not by the
installed wheel/native CLI at runtime.

Bash and Zsh completion loading depends on shell initialization, installation
method and directory permissions. See [file rules](configuration.md#file-and-field-rules).
Never disable Zsh completion security audits merely to install completion.

The tray companion is separate from the CLI. Version 0.2.3 supports 0.4.x–0.7.x;
0.2.2 supports through 0.6.x, 0.2.1 through 0.5.x, 0.2.0 supports 0.4.x.
Native installation with TRAY=1 or make install TRAY=1 is explicit; it does not
launch the tray or enable startup. Updates retain existing tray selections.
The Linux tray requires compatible AppIndicator/Ayatana support; macOS requires
Python 3.13+ and Cocoa. WSL uses the portable Windows app with explicit selected
distribution, absolute Linux interpreter and optional WSL user; no native Windows
CLI execution. Read [tray reference](configuration.md#optional-tray-and-json-observations)
and [portable setup](https://github.com/hayyaun/dwork/blob/main/docs/companion/README.md#set-up-the-portable-app).
Do not silently start a stopped WSL distribution or change its default selection.
Quit stops the tray, not workloads. Native login startup is a separate explicit
choice; Windows supports a user-created shortcut, not app-managed startup.

## Workspace lifecycle and ownership

- `register NAME` remembers the workspace without activation; `list` lists it,
  `switch NAME` activates, `forget NAME` removes only registration. Explicit
  re-registration is required when saved Compose identity or service selection
  changes. A default YAML name does not rename a saved registration.
- Ordinary scan registers valid configured workspaces and also offers a
  Compose-only picker; it never starts/stops workloads. It skips explicit
  host-service registration candidates. Use read-only JSON discovery where
  supported, or scan dry-run on older versions. Explicit scan/add and lock/group
  changes require user direction.
- Named `up` leaves others running; bare `up` is current-workspace switch.
  Named `down` limits shutdown scope. Bare down covers all eligible registered
  workloads. Switch and down share shutdown planning: outgoing owned tasks,
  reverse-order host services, then containers on the current Docker target.
  Destination startup follows successful shutdown. Local tasks across saved
  Docker targets remain considered. Selected registrations and discovered
  children are protected during a switch, as are YAML/local locks and
  DWORK_KEEP_PROJECTS. Missing directories retain saved ownership.
- A registered host-service unit requires exact ownership and project-local cwd;
  changed invocation fails closed. Only project-owned user units are supported,
  not root units. For new transient units use optional argv and non-secret
  environment; startup waits on verified dependencies and health gates.
- Group membership is not protection. Overlapping groups have no reference
  counting. A combined switch requires its own consent plus member confirmations;
  task/browser prompts remain separate. See [groups](configuration.md#reusable-named-groups).
- Selected-workspace tracked tasks stay running; approved configured tasks can
  launch again. Visible terminal windows stay open at a shell prompt after
  shutdown; browser windows stay open. A declined terminal does not cancel
  browser entries. Failed HTTP readiness stops subsequent browser openings;
  previous completed changes are not automatically undone.
- Explicit named up/switch with `--confirm-plan` requires fresh consent even
  when YAML opts out. Do not treat internal typed plans/actions/results as YAML
  fields, a resume API, or approval. Keep registration, group, plan, task, browser
  prompts separate and preserve live lock rechecks before any stop.

## Diagnostics and recovery

- Parse is not full validation. `dwork validate` resolves path/Compose
  references; `dwork --dry-run` inspects live plan conditions without applied
  changes. `doctor` checks environment/openers without contacting HTTP pages or
  opening apps. Missing dependencies and launch warnings still matter.
- Compose-enabled previews need Docker/Compose and daemon access. Host-only
  validation needs no Docker. A host-only switch still needs Docker if outgoing
  Compose registrations exist. Use exact runtime help for unsupported flags.
- Invocation-relative explicit Compose/global options differ from YAML-relative
  compose.files/task cwd. Set SHELL/DWORK_TERMINAL before calling Dwork; caller
  PATH or task-relative executable determines command preflight. Readiness
  timeouts must be numeric, positive and <=3600; container inspection is included
  in terminal health timeouts. macOS tracked tasks need Python 3.13+.
- For shutdown failure record exact error, Python/package version and platform.
  Preserve authenticated task-controller records; never send signals based on
  saved PID records or delete records to bypass inaccessible controllers.
  Current builds block planning if eligible owned task controllers are unreachable.
  Restore controller access before retrying. Locks and selected exclusions remain.
- For partial failure distinguish completed, already-finished, skipped and
  unconfirmed actions. Dispatched tasks are not proven ready. Restore containers
  only if the reported action actually stopped them; never infer commands from
  task labels. An interrupted Make upgrade may be retried with the same prefix
  and completion directories or removed as a marked partial installation.
  Ownership hashes and linked-path rejection protect user edits; do not bypass.
- Stable package checks are distinct from exact checkout checks. Routine CI
  does not establish full native UI, Intel/macOS or WSL verification. Feature
  availability must be confirmed from the installed runtime.

## Integrations and observation

See [integration contracts](https://github.com/hayyaun/dwork/tree/main/integrations)
and [agent skill setup](https://github.com/hayyaun/dwork/blob/main/docs/skills/README.md).
All clients are optional and independently installed. Do not infer marketplace
publication from source folders or preview builds.

Dwork is the lifecycle policy owner. Use configured, trusted local executable
paths and literal argument arrays, not shell interpolation or direct service
control. `list --json`/`status --json` emit version-1 structured observations;
unavailable Docker/container/task data is unknown, never zero. Use `list --json
--metrics` separately for container-only CPU/memory; host-task and host-service
usage are excluded. Host service state is not HTTP readiness.

Read-only discovery: `scan PATH... --json`; registration: `scan --add PATH`.
Do not scrape table output or call ordinary scan as a non-mutating query. UI
actions use interactive CLI or relay each matching live CLI prompt to a real
human, never pre-answer private frontend protocol files. Fresh plan approval is
required for explicit named up/switch. Noctalia IPC is opt-in; reject malformed
or oversized requests without retrying mutations; correlate operation status
before another action. A broken/closed frontend must decline outstanding prompts.

MCP is read-only: inventory, status, bounded discovery and planned operations.
Agent skills guide configuration; neither skills, MCP nor app connectors permit
unattended lifecycle operations. Local plugin packages use user-machine CLI
resources where installed; a cloud agent cannot assume access to local workspaces.
A CI validation action is configuration-only: never register, start or stop
workloads. Distinguish a source preview, local install, headless tests, native UI
smoke, and a reviewed marketplace listing.

For the public project, the [README](https://github.com/hayyaun/dwork) provides
a product tour and getting started. The canonical skill is available via
[skills.sh](https://www.skills.sh/hayyaun/dwork/dwork). For work on Dwork itself,
see its project development/publishing guides rather than assuming user-project
workspace configuration authorizes builds, releases or website launches.
