# Dwork Workspaces for JetBrains IDEs

**Source preview — not published to JetBrains Marketplace.**

A small, native IntelliJ Platform tool window for registered
[Dwork](https://github.com/hayyaun/dwork) workspaces. The plugin does not manage
Docker itself, own a separate workspace registry, or implement service lifecycle
policy. It invokes the local Dwork CLI.

## Requirements

- A local Linux or macOS JetBrains IDE, with a trusted project.
- Dwork CLI 0.7.0+ installed on the same host as the IDE.
- Development SDK: IntelliJ IDEA 2026.2.7 (build 262.13339.17),
  Java 25, Gradle 9.9.4 and IntelliJ Platform Gradle Plugin 2.20.1.
  The candidate compatibility range is 262.13339.17–263.*; the verifier
  targets the current and previous stable IDE releases (2026.3.2 and 2026.2.7).
  This range is a build target, not a claim of completed compatibility testing.
  Other JetBrains products (PyCharm, WebStorm, GoLand, etc.) and future IDE
  releases require their own verification. See the official [build-number
  reference](https://plugins.jetbrains.com/docs/intellij/build-number-ranges.html).
- Native Windows, Gateway/remote development and split mode are not supported
  by this source preview. It does not install Dwork or any runtime on the host.

## Build and install locally

In this directory, after installing a JDK 25 and Gradle 9.9.4:

```sh
# The real CLI regression test uses an isolated registry and needs PyYAML.
python3 -m pip install -r ../../requirements.txt
gradle --no-daemon test buildPlugin
gradle --no-daemon verifyPlugin
```

Gradle downloads the pinned IntelliJ SDK and both target IDEs for verification; use a development machine or CI
runner with sufficient disk space and memory. The plugin archive appears
under `build/distributions/`. A full IDE build and Plugin Verifier must pass
before distributing it as compatible. To try an archive, choose **Settings →
Plugins → Install Plugin from Disk**, or use `gradle runIde` with an isolated
development profile. No Marketplace token is needed for local builds.

## Use

1. Open the **Dwork** tool window on the right side of a trusted project.
2. Select a registered workspace. The list shows CLI status strings; its detail
   pane includes directory availability, known container/task/host-service
   counts and reported protections. Unknown counts remain unknown.
3. **Refresh** performs a read-only `dwork list --json` observation. No
   continuous polling or background service is installed.
4. Use **Preview** to display the selected Start, Stop or Switch dry run without
   approving it.
5. Use **Start**, **Stop**, or **Switch** to initiate a named CLI operation.
   **Switch & Open** additionally opens the selected project in a new IDE frame
   only after a successful, non-declined Switch. **Open Folder** changes no
   Dwork workloads and uses the IDE's own import/trust flow.
6. For every fresh CLI-generated confirmation, review the plan and deliberately
   choose **Approve**; declining or closing the modal denies consent. Subsequent
   CLI task and browser prompts are shown separately. The output pane contains
   CLI operation diagnostics and the final exit code.

Use **Settings → Tools → Dwork Workspaces** (or the tool window Settings
button) to choose an absolute path to the executable. Empty means search
absolute PATH entries and `~/.local/bin/dwork`. This is an application
preference; repository settings cannot select an executable. In Safe Mode,
commands remain disabled until the IDE marks the project trusted.

## Safety and verification

- Uses [version 1 JSON](../../docs/json/README.md) and the [local frontend
  consent protocol](../../docs/usage/README.md#local-graphical-frontend-integration).
- No shell interpolation, direct Docker/service calls, telemetry, or
  installation during plugin use. The CLI receives fixed, explicitly named
  argument arrays; registration identity is rechecked before actions.
- Start and Switch always pass `--confirm-plan`. Consent uses a fresh
  owner-only directory and an atomic reply to the exact request ID. The
  consent modal cannot appear before the CLI's exact stdout marker. A preview
  is not consent. Expired, dismissed, invalid or truncated plans fail closed.
- Before the first prompt, preflight is limited to 60 seconds; after consent,
  the CLI remains in charge of its operation and locks. An IDE dialog timeout
  or view close cannot grant consent or kill an already-approved operation.
- Headless JUnit tests cover schema validation, unknown values, literal
  argument allowlists, exact prompt identity, fresh repeated confirmations,
  delayed marker, timeouts, oversized plan fail-closed behavior, and a real
  Dwork CLI using a disposable host-only registry.
- Native smoke test still required: load the development plugin in a fresh IDE;
  create two disposable host-only registrations, verify list/detail and
  keyboard navigation, preview all three operations, decline Start and
  Switch & Open (no folder opened), close a consent dialog (no workload
  changes), and test the user preference/missing executable. Test Safe Mode and
  the new-frame open action. Repeat on each claimed product/IDE build and OS.

## Marketplace release

Publish only after the SDK build, Plugin Verifier and the native smoke test.
A personal JetBrains account, Marketplace developer agreement and vendor
profile are required for the first upload; see the official
[uploading guide](https://plugins.jetbrains.com/docs/marketplace/uploading-a-new-plugin.html).
Include the repository source link and an accurate compatibility range.
JetBrains reviews the archive; a successful local build does not imply
Marketplace approval. A future automated update can use a dedicated
publication token stored in a secret, never in this repository.
